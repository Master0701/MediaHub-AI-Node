"""Private DEV bundle ownership and fixed path registry; no automatic activation.

This is a trusted local installer operation with the Node stopped. Never call it
from a network endpoint. Unknown or changed files are retained, not adopted.
"""

import hashlib
import json
import os
import re
import stat
import tempfile
from contextlib import contextmanager
from pathlib import Path

from . import voice_models as m
from . import voice_runtime as v

BINDING = "voice_managed_binding.json"
RUNTIME = "voice_managed_runtime"
MODELS = "voice_managed_models"
OWNER = "mediahub.voice_assistant"
ACTIVE = "voice_managed_active.json"
ACTIVE_DOC = {"schema": 1, "scope": m.ACK, "owner": OWNER}
PYTHON_FOLDER = "cpython-3.12.10-x64-astral-20250409"


def _active(base):
    path = v._plain(base / ACTIVE, missing=True)
    if not path.exists():
        return False
    if not path.is_file() or path.stat().st_size > 1024:
        raise ValueError("Unknown managed activation marker")
    marker = json.loads(path.read_text(encoding="utf-8"))
    if (
        marker not in (ACTIVE_DOC, {**ACTIVE_DOC, "scope": m.RELEASE_SCOPE})
        or type(marker["schema"]) is not int
    ):
        raise ValueError("Unknown managed activation marker")
    return True


def bind(base, managed, *, approved=False, node_stopped=False, license_ack=None):
    """Select fixed managed stores for the next private DEV Node start.

    Never starts capture or changes legacy assets. Common Python must already be
    present in the usual runtime layout. Health checks are not inference tests.
    """
    if license_ack != m.ACK:
        raise ValueError("Private model acknowledgement required")
    with _locked(base, approved, node_stopped) as base:
        doc = _read(base)
        if doc is None or doc["scope"] != m.ACK or OWNER not in doc["owners"]:
            raise ValueError("Private Voice consumer is not registered")
        managed = v._plain(Path(managed).resolve(strict=True))
        canonical = (base / "private_python" / PYTHON_FOLDER / "python.exe").resolve(strict=True)
        if canonical != managed:
            raise ValueError("Shared Python path mismatch")
        already = _active(base)
        if (
            doc["snapshots"][RUNTIME] is None
            or _snapshot(base / RUNTIME) != doc["snapshots"][RUNTIME]
        ):
            raise ValueError("Managed runtime is unowned or changed")
        _verify(base, managed)
        if not already:
            with (base / ACTIVE).open("x", encoding="utf-8") as f:
                json.dump(ACTIVE_DOC, f, sort_keys=True)
        return {
            "paths": _paths(base),
            "owners": doc["owners"],
            "activation_ready": True,
            "capture_started": False,
            "inference_verified": False,
            "production_ready": False,
            "reused": already,
        }


def unbind(base, *, approved=False, node_stopped=False):
    """Remove only the exact private activation marker, never the legacy marker."""
    with _locked(base, approved, node_stopped) as base:
        if not _active(base):
            return {"unbound": False}
        v._plain(base / ACTIVE).unlink()
        return {"unbound": True}


def _base(base):
    p = v._plain(base)
    if not p.is_dir():
        raise ValueError("Dedicated local runtime root required")
    return p


def _owner(owner):
    if (
        not isinstance(owner, str)
        or not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{1,127}", owner)
        or ".." in owner
    ):
        raise ValueError("Invalid local consumer ID")
    return owner


@contextmanager
def _locked(base, approved, node_stopped):
    if approved is not True or node_stopped is not True:
        raise ValueError("Explicit approval and stopped Node required")
    base = _base(base)
    lock = base / ".voice-managed.lock"
    with lock.open("x", encoding="ascii") as f:
        f.write("private DEV bundle operation\n")
    try:
        for path in (
            base / RUNTIME / ".voice-runtime-install.lock",
            base / MODELS / ".model-install.lock",
        ):
            if os.path.lexists(path):
                raise ValueError("Another voice install is active")
        yield base
    finally:
        lock.unlink()


def _paths(base):
    return {
        kind: {
            "python": str(base / RUNTIME / kind / "venv" / "Scripts" / "python.exe"),
            "models": str(base / MODELS / kind),
        }
        for kind in ("piper", "wake")
    }


def _snapshot(root):
    """Record exact files and directories without following any links."""
    v._plain(root)
    if not root.is_dir():
        raise ValueError("Managed directory missing")
    entries = {}
    for folder, dirs, files in os.walk(
        root, followlinks=False, onerror=lambda e: (_ for _ in ()).throw(e)
    ):
        for name in sorted(dirs + files):
            p = v._plain(Path(folder) / name)
            s = p.lstat()
            key = p.relative_to(root).as_posix()
            if stat.S_ISDIR(s.st_mode):
                entries[key] = None
            elif stat.S_ISREG(s.st_mode) and s.st_nlink == 1:
                with p.open("rb") as f:
                    entries[key] = hashlib.file_digest(f, "sha256").hexdigest()
            else:
                raise ValueError("Special or hardlinked path refused: " + key)
    return entries


def _runtime_specs(scope):
    if scope == m.RELEASE_SCOPE:
        from .voice_release_assets import runtime_specs

        return runtime_specs()
    return v.ARCHIVES


def _runtime_scope(scope):
    return m.RELEASE_SCOPE if scope == m.RELEASE_SCOPE else "private_dev_only"


def _pins(scope=m.ACK):
    return {
        "archives": {k: s["sha256"] for k, s in _runtime_specs(scope).items()},
        "models": {m._key(s): s["sha256"] for s in m.ASSETS},
    }


def _read(base):
    path = v._plain(base / BINDING, missing=True)
    if not path.exists():
        return None
    if not path.is_file() or path.stat().st_size > 16 * 1024 * 1024:
        raise ValueError("Unknown voice binding")
    doc = json.loads(path.read_text(encoding="utf-8"))
    if (
        not isinstance(doc, dict)
        or set(doc) != {"schema", "scope", "pins", "owners", "snapshots"}
        or type(doc["schema"]) is not int
        or doc["schema"] != 1
        or doc["scope"] not in m.SCOPES
        or doc["pins"] != _pins(doc["scope"])
        or not isinstance(doc["owners"], list)
        or not isinstance(doc["snapshots"], dict)
        or set(doc["snapshots"]) != {RUNTIME, MODELS}
    ):
        raise ValueError("Unknown voice binding")
    if sorted(set(_owner(x) for x in doc["owners"])) != doc["owners"]:
        raise ValueError("Invalid owner registry")
    for snap in doc["snapshots"].values():
        if snap is not None and (
            not isinstance(snap, dict)
            or any(
                not isinstance(k, str)
                or not k
                or "\\" in k
                or ":" in k
                or any(x in ("", ".", "..") for x in k.split("/"))
                or (
                    h is not None
                    and (not isinstance(h, str) or not re.fullmatch("[a-f0-9]{64}", h))
                )
                for k, h in snap.items()
            )
        ):
            raise ValueError("Invalid ownership snapshot")
    return doc


def _write(base, doc):
    path = v._plain(base / BINDING, missing=True)
    fd, temp = tempfile.mkstemp(prefix=".voice-binding-", dir=base)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(doc, f, sort_keys=True, indent=2)
        os.replace(temp, path)
    finally:
        Path(temp).unlink(missing_ok=True)


def _verify(base, managed, scope=None):
    doc = _read(base)
    scope = (doc["scope"] if doc else m.ACK) if scope is None else scope
    if doc is not None and doc["scope"] != scope:
        raise ValueError("Mixed private and regular Voice stores refused")
    specs = _runtime_specs(scope)
    managed = v._plain(Path(managed).resolve(strict=True))
    for kind, spec in specs.items():
        root = v._plain(base / RUNTIME / kind)
        marker = v._plain(root / "runtime_receipt.json")
        if marker.stat().st_size > 8192 or json.loads(
            marker.read_text(encoding="utf-8")
        ) != v._marker(kind, managed, spec, _runtime_scope(scope)):
            raise ValueError("Invalid runtime receipt")
        v._health(kind, root, managed, spec)
        if kind == "piper" and (
            os.path.lexists(root / "venv_cuda")
            or os.path.lexists(root / "cuda_runtime_receipt.json")
        ):
            v.verify_cuda(root, managed, _runtime_scope(scope), specs)
    store = v._plain(base / MODELS)
    receipt, expected = m.receipt_selection(store / "model_receipt.json")
    if receipt is None or receipt["scope"] != scope:
        raise ValueError("Model receipt missing or wrong scope")
    for key, spec in expected.items():
        m._verify(v._plain(store / key), spec)


def prepare(
    base,
    managed,
    archives,
    sources,
    *,
    approved=False,
    node_stopped=False,
    license_ack=None,
    cuda_wheels=None,
    cuda_ack=None,
    groups=None,
):
    """Provision both stores, then record references. No activation manifest.

    If a subsequent phase fails, previously verified stores remain available for
    retry; they are not silently claimed as newly owned on retry.
    """
    if license_ack != m.ACK:
        raise ValueError("Private model acknowledgement required")
    with _locked(base, approved, node_stopped) as base:
        doc = _read(base)
        if doc is not None and doc["scope"] != m.ACK:
            raise ValueError("Regular Voice stores cannot be modified by DEV preparation")
        # Never adopt an existing untracked tree as owned.
        new_runtime = not os.path.lexists(base / RUNTIME)
        new_models = not os.path.lexists(base / MODELS)
        # Preserve the old call contract when CUDA is not requested.
        cuda_options = (
            {}
            if cuda_wheels is None and cuda_ack is None
            else {"cuda_wheels": cuda_wheels, "cuda_ack": cuda_ack}
        )
        rt = v.prepare_dev(base / RUNTIME, managed, archives, approved=True, **cuda_options)
        model_options = {} if groups is None else {"groups": groups}
        models = m.prepare_dev(
            base, sources, approved=True, license_ack=license_ack, **model_options
        )
        _verify(base, managed)
        if doc is None:
            doc = {
                "schema": 1,
                "scope": m.ACK,
                "pins": _pins(),
                "owners": [],
                "snapshots": {RUNTIME: None, MODELS: None},
            }
        if (
            new_runtime
            and doc["snapshots"][RUNTIME] is None
            and all(not row["reused"] for row in rt["profiles"].values())
        ):
            doc["snapshots"][RUNTIME] = _snapshot(base / RUNTIME)
        if (
            new_models
            and doc["snapshots"][MODELS] is None
            and all(row["created_by_installer"] and not row["reused"] for row in models["assets"])
        ):
            doc["snapshots"][MODELS] = _snapshot(base / MODELS)
        doc["owners"] = sorted(set(doc["owners"]) | {OWNER})
        _write(base, doc)
        return {
            "paths": _paths(base),
            "owners": doc["owners"],
            "runtime": rt,
            "models": models,
            "activation_ready": False,
            "production_ready": False,
        }


def acquire(base, managed, owner, *, approved=False, node_stopped=False):
    """Trusted future local consumer registration; not an HTTP API."""
    owner = _owner(owner)
    with _locked(base, approved, node_stopped) as base:
        doc = _read(base)
        if doc is None:
            raise ValueError("Voice binding missing")
        _verify(base, managed)
        doc["owners"] = sorted(set(doc["owners"]) | {owner})
        _write(base, doc)
        return {"owners": doc["owners"], "paths": _paths(base), "activation_ready": False}


def release(base, owner, *, approved=False, node_stopped=False, remove_unused=False):
    """Explicit removal of a registered reference; only exact owned trees deleted.

    All deletion paths come from a fresh scan of fixed local roots, never from
    the registry. A mismatch retains that complete tree. No shared Python, legacy
    DEV links, archives, chat data or unregistered trees are ever removed.
    """
    owner = _owner(owner)
    if type(remove_unused) is not bool:
        raise ValueError("Explicit removal policy required")
    with _locked(base, approved, node_stopped) as base:
        doc = _read(base)
        if doc is None or owner not in doc["owners"]:
            raise ValueError("Unknown registered consumer")
        # An active managed selection must be explicitly unbound before Jarvis loses its reference.
        if _active(base) and (owner == OWNER or len(doc["owners"]) == 1):
            raise ValueError("Managed voice is bound; stop and unbind first")
        # An active legacy manifest is never modified; do not delete while it exists.
        if remove_unused and os.path.lexists(base / "voice_assets.json"):
            raise ValueError("Active asset manifest present; stop and unbind first")
        remaining = sorted(set(doc["owners"]) - {owner})
        result = {"owners": remaining, "removed": [], "retained": {}}
        for name, snap in doc["snapshots"].items():
            if remaining or not remove_unused:
                result["retained"][name] = "referenced" if remaining else "retention_selected"
                continue
            if snap is None:
                result["retained"][name] = "not_owned"
                continue
            try:
                actual = _snapshot(base / name)
            except (OSError, ValueError):
                result["retained"][name] = "missing_or_unsafe"
                continue
            if actual != snap:
                result["retained"][name] = "changed_or_untracked"
                continue
            # Delete only enumerated entries, recheck no link before every operation.
            for key, h in sorted(actual.items(), key=lambda x: x[0].count("/"), reverse=True):
                p = v._plain(base / name / key)
                if h is None:
                    p.rmdir()
                else:
                    if not p.is_file() or p.stat().st_nlink != 1:
                        raise ValueError("Managed file changed during removal")
                    with p.open("rb") as f:
                        if hashlib.file_digest(f, "sha256").hexdigest() != h:
                            raise ValueError("Managed file changed during removal")
                    p.unlink()
            v._plain(base / name).rmdir()
            result["removed"].append(name)
            doc["snapshots"][name] = None
            _write(base, doc)  # persist each completed tree; failure stays conservative
        doc["owners"] = remaining
        _write(base, doc)
        return result


def prepare_release(
    base,
    managed,
    *,
    approved=False,
    node_stopped=False,
    license_ack=None,
    cuda=False,
    local_folder=None,
):
    """Prepare verified regular assets before workers start, using existing stores.

    The caller must enforce exclusive stopped-node maintenance. Local sources
    remain a local-only option and never enable public downloads.
    """
    from . import voice_release_assets as release_assets

    if (
        approved is not True
        or node_stopped is not True
        or license_ack != release_assets.RELEASE_ACK
    ):
        raise ValueError(
            "Explicit stopped-node Voice installation and model terms acceptance required"
        )
    with _locked(base, approved, node_stopped) as base:
        doc = _read(base)
        if any(
            os.path.lexists(base / name) for name in ("voice_reviewed_runtime", "voice_assets.json")
        ):
            raise ValueError("Legacy Voice store present; no automatic adoption")
        if doc is not None and doc["scope"] != m.RELEASE_SCOPE:
            raise ValueError("Private Voice stores require explicit existing maintenance")
        if doc is None and any(os.path.lexists(base / name) for name in (RUNTIME, MODELS, ACTIVE)):
            raise ValueError("Untracked Voice stores; no automatic adoption")
        managed = v._plain(Path(managed).resolve(strict=True))
        if managed != (base / "private_python" / PYTHON_FOLDER / "python.exe").resolve(strict=True):
            raise ValueError("Shared Python path mismatch")
        if doc is not None:
            if OWNER not in doc["owners"]:
                raise ValueError("No regular Voice owner registered")
            if any(
                doc["snapshots"][name] is None or _snapshot(base / name) != doc["snapshots"][name]
                for name in (RUNTIME, MODELS)
            ):
                raise ValueError("Existing regular Voice stores changed")
            _verify(base, managed, m.RELEASE_SCOPE)
            if cuda and not (base / RUNTIME / "piper" / "cuda_runtime_receipt.json").is_file():
                raise ValueError(
                    "Existing CPU store retained; CUDA needs separate confirmed maintenance"
                )
            return {"ready": True, "reused": True, "paths": _paths(base), "bound": _active(base)}
        created = []
        try:
            with release_assets.inputs(
                base, confirmed=True, license_ack=license_ack, cuda=cuda, local_folder=local_folder
            ) as data:
                # Both roots were absent and are protected by the same maintenance lock.
                (base / RUNTIME).mkdir(exist_ok=False)
                created.append(base / RUNTIME)
                rt = v.prepare_release(
                    base / RUNTIME,
                    managed,
                    data["archives"],
                    approved=True,
                    cuda_wheels=data["cuda_wheels"],
                    license_ack=license_ack,
                )
                (base / MODELS).mkdir(exist_ok=False)
                created.append(base / MODELS)
                mr = m.prepare_release(
                    base, data["sources"], approved=True, license_ack=license_ack
                )
                _verify(base, managed, m.RELEASE_SCOPE)
                if any(row["reused"] for row in rt["profiles"].values()) or any(
                    row["reused"] or not row["created_by_installer"] for row in mr["assets"]
                ):
                    raise ValueError("Unexpected pre-existing files in fresh Voice stores")
                doc = {
                    "schema": 1,
                    "scope": m.RELEASE_SCOPE,
                    "pins": _pins(m.RELEASE_SCOPE),
                    "owners": [OWNER],
                    "snapshots": {name: _snapshot(base / name) for name in (RUNTIME, MODELS)},
                }
                _write(base, doc)
        except BaseException:
            # Only the fresh roots created by this exclusive operation, not caches,
            # other plugins, shared Python, or legacy stores.
            if not (base / BINDING).exists():
                import shutil

                for path in reversed(created):
                    if path.exists():
                        v._plain(path)
                        # Refuse unexpected links anywhere in a tree before deletion.
                        _snapshot(path)
                        shutil.rmtree(path)
            raise
        return {"ready": True, "reused": False, "paths": _paths(base), "bound": False}


def bind_release(base, managed, *, approved=False, node_stopped=False, license_ack=None):
    from .voice_release_assets import RELEASE_ACK

    if license_ack != RELEASE_ACK:
        raise ValueError("Explicit Voice model terms acceptance required")
    with _locked(base, approved, node_stopped) as base:
        doc = _read(base)
        if doc is None or doc["scope"] != m.RELEASE_SCOPE or OWNER not in doc["owners"]:
            raise ValueError("Regular Voice stores not prepared")
        managed = v._plain(Path(managed).resolve(strict=True))
        if managed != (base / "private_python" / PYTHON_FOLDER / "python.exe").resolve(strict=True):
            raise ValueError("Shared Python path mismatch")
        if any(
            doc["snapshots"][name] is None or _snapshot(base / name) != doc["snapshots"][name]
            for name in (RUNTIME, MODELS)
        ):
            raise ValueError("Regular Voice stores changed")
        _verify(base, managed, m.RELEASE_SCOPE)
        marker = {**ACTIVE_DOC, "scope": m.RELEASE_SCOPE}
        if _active(base):
            if json.loads((base / ACTIVE).read_text(encoding="utf-8")) != marker:
                raise ValueError("Wrong Voice activation scope")
        else:
            with (base / ACTIVE).open("x", encoding="utf-8") as f:
                json.dump(marker, f, sort_keys=True)
        return {
            "activation_ready": True,
            "capture_started": False,
            "inference_verified": False,
            "paths": _paths(base),
            "scope": m.RELEASE_SCOPE,
        }
