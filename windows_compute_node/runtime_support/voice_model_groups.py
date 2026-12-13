"""Private offline model group changes, with existing lifecycle ownership rules."""

import json
import os
import shutil
import tempfile
from pathlib import Path

from . import voice_lifecycle as life
from . import voice_models as m
from . import voice_runtime as v


def _atomic(path, data):
    fd, name = tempfile.mkstemp(prefix=".voice-model-receipt-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def change_groups(base, desired, sources, *, approved=False, node_stopped=False, license_ack=None):
    """Change the selected group set only while unbound and exclusively owned.

    This is not a network install. Existing files are moved, never copied for
    rollback. Only newly requested models are copied from explicitly pinned input.
    No unowned, shared or modified model may be removed.
    """
    if license_ack != m.ACK:
        raise ValueError("Private model acknowledgement required")
    if desired is None:
        raise ValueError("Explicit model groups required")
    wanted = m.selected_assets(desired)
    with life._locked(base, approved, node_stopped) as base:
        if life._active(base) or os.path.lexists(base / "voice_assets.json"):
            raise ValueError("Unbind Voice before changing models")
        doc = life._read(base)
        if doc is None or doc["scope"] != m.ACK or doc["owners"] != [life.OWNER]:
            raise ValueError("Exclusive registered owner required")
        store = v._plain(base / life.MODELS)
        snap = doc["snapshots"][life.MODELS]
        if snap is None or life._snapshot(store) != snap:
            raise ValueError("Model ownership missing or changed")
        receipt = store / "model_receipt.json"
        prior, current = m.receipt_selection(receipt)
        if prior is None or any(not x["created_by_installer"] for x in prior["assets"].values()):
            raise ValueError("Unowned model assets")
        for k, spec in current.items():
            m._verify(v._plain(store / k), spec)
        # No untracked model files may be removed, even with an owned snapshot.
        if {k for k, h in snap.items() if h is not None} != set(current) | {"model_receipt.json"}:
            raise ValueError("Unknown model files")
        add = set(wanted) - set(current)
        remove = set(current) - set(wanted)
        if not isinstance(sources, dict) or set(sources) != add:
            raise ValueError("Exactly the new model source files required")
        inputs = {}
        for k in sorted(add):
            dest = v._plain(store / k, missing=True)
            if os.path.lexists(dest):
                raise ValueError("Target already exists")
            inputs[k] = v._plain(Path(sources[k]).resolve(strict=True))
            m._verify(inputs[k], wanted[k])
        if not add and not remove:
            return {"added": [], "removed": [], "groups": list(desired), "production_ready": False}
        # Stage additions and move removals into the same-volume scratch area.
        # Retain scratch on unexpected rollback failure; never silently delete it.
        old_receipt = receipt.read_bytes()
        old_binding = (base / life.BINDING).read_bytes()
        scratch = Path(tempfile.mkdtemp(prefix=".voice-model-transaction-", dir=base))
        moved = []
        created = []
        dirs = []
        success = False
        rollback_ok = False
        try:
            for k, src in inputs.items():
                dst = scratch / "new" / k
                dst.parent.mkdir(parents=True, exist_ok=True)
                with src.open("rb") as f, dst.open("xb") as g:
                    shutil.copyfileobj(f, g)
                m._verify(dst, wanted[k])
            for k in sorted(remove):
                src = v._plain(store / k)
                m._verify(src, current[k])
                dst = scratch / "removed" / k
                dst.parent.mkdir(parents=True, exist_ok=True)
                src.rename(dst)
                moved.append((src, dst))
            for k in sorted(add):
                dest = v._plain(store / k, missing=True)
                m._mkdir(dest.parent, dirs)
                (scratch / "new" / k).rename(dest)
                created.append(dest)
                m._verify(dest, wanted[k])
            updated = {
                "schema": 1,
                "scope": m.ACK,
                "redistribution_approved": False,
                "assets": {
                    k: {"sha256": s["sha256"], "bytes": s["bytes"], "created_by_installer": True}
                    for k, s in wanted.items()
                },
            }
            _atomic(receipt, json.dumps(updated, indent=2).encode("utf-8"))
            m.receipt_selection(receipt)
            doc["snapshots"][life.MODELS] = life._snapshot(store)
            life._write(base, doc)
            success = True
            return {
                "added": sorted(add),
                "removed": sorted(remove),
                "groups": list(desired),
                "production_ready": False,
            }
        except BaseException:
            for path in reversed(created):
                v._plain(path).unlink()
            for path in reversed(dirs):
                v._plain(path).rmdir()
            for src, dst in reversed(moved):
                dst.rename(src)
            _atomic(receipt, old_receipt)
            _atomic(base / life.BINDING, old_binding)
            rollback_ok = True
            raise
        finally:
            if success or rollback_ok:
                shutil.rmtree(scratch)
