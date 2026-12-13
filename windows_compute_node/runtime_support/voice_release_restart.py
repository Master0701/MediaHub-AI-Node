"""One-shot regular Voice install/remove, using the existing stopped-node restart.
Only authenticated, confirmed plans can stage an operation. No caller path or URL
is stored; the package copy is bound to the approved digest. The launcher consumes
only a handoff written after successful shutdown. Never auto-retry an operation.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import time
from pathlib import Path

from . import voice_release_assets as assets
from . import voice_release_registration as registration
from . import voice_remote_maintenance as tickets

LOG = logging.getLogger(__name__)
RECEIPT = "voice-release-restart.json"
PENDING = {"staged", "queued", "handoff", "executing"}
TERMINAL = {"completed", "failed", "expired"}
PLUGIN = registration.PLUGIN


def _read(base):
    p = tickets._plain(base / RECEIPT, missing=True)
    if not p.exists():
        return None
    if not p.is_file() or p.stat().st_nlink != 1 or p.stat().st_size > 8192:
        raise ValueError("Unsafe regular Voice receipt")
    d = json.loads(p.read_text(encoding="utf-8"))
    if (
        not isinstance(d, dict)
        or set(d) != {"schema", "id", "action", "state", "sha256", "cuda", "expires", "error"}
        or type(d["schema"]) is not int
        or d["schema"] != 1
        or not isinstance(d["id"], str)
        or not re.fullmatch("[a-f0-9]{32}", d["id"])
        or d["action"] not in ("install", "remove")
        or d["state"] not in PENDING | TERMINAL
        or not isinstance(d["sha256"], str)
        or not re.fullmatch("[a-f0-9]{64}", d["sha256"])
        or type(d["cuda"]) is not bool
        or type(d["expires"]) is not int
        or not isinstance(d["error"], str)
        or len(d["error"]) > 128
    ):
        raise ValueError("Invalid regular Voice receipt")
    return d


def _write(base, doc):
    import tempfile

    p = tickets._plain(base / RECEIPT, missing=True)
    if p.exists() and (not p.is_file() or p.stat().st_nlink != 1):
        raise ValueError("Unsafe regular Voice receipt")
    fd, name = tempfile.mkstemp(prefix=".voice-release-", dir=base)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(doc, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(name, p)
    finally:
        Path(name).unlink(missing_ok=True)


def _package(base, doc):
    return tickets._plain(base / ("voice-release-" + doc["id"] + ".mhaiplugin"), missing=True)


def _discard(base, doc):
    p = _package(base, doc)
    if p.exists():
        if not p.is_file() or p.stat().st_nlink != 1:
            raise ValueError("Unsafe staged Voice package")
        p.unlink()


def status(root):
    try:
        d = _read(tickets._base(root))
        if d is None:
            return {"state": "idle"}
        return {k: d[k] for k in ("id", "action", "state", "sha256", "cuda", "error", "expires")}
    except (OSError, ValueError):
        return {"state": "unavailable"}


def _free(base):
    if tickets.status(base)["state"] in ("armed", "queued", "executing", "unavailable"):
        raise ValueError("Private Voice maintenance pending")
    old = _read(base)
    if old is not None:
        if old["state"] in PENDING:
            if old["state"] not in ("staged", "queued") or old["expires"] > int(time.time()):
                raise ValueError("Regular Voice maintenance pending; inspect status")
            old["state"] = "expired"
            old["error"] = "approval_expired"
            _write(base, old)
        _discard(base, old)


def check_install(root, *, cuda=False, license_ack=None):
    base = tickets._base(root)
    if license_ack != assets.RELEASE_ACK:
        raise ValueError("Explicit Voice model terms acceptance required")
    local_folder = registration.local_release_folder(cuda=cuda)
    if local_folder is None and not assets.public_ready(cuda=cuda):
        raise ValueError("Public Voice assets not approved; no restart or download")
    target = base / "plugins" / PLUGIN
    if os.path.lexists(target):
        raise ValueError("Remove existing Voice plugin through its appropriate maintenance first")
    if any(
        os.path.lexists(base / name) for name in ("voice_reviewed_runtime", "voice_assets.json")
    ):
        raise ValueError("Private Voice resources require existing local maintenance")
    with tickets._lock(base):
        _free(base)


def stage_install(root, package, digest, request_id, *, cuda=False, license_ack=None):
    base = tickets._base(root)
    check_install(base, cuda=cuda, license_ack=license_ack)
    registration.validate_archive(package)
    data = tickets._plain(package).read_bytes()
    if hashlib.sha256(data).hexdigest() != digest or not re.fullmatch("[a-f0-9]{32}", request_id):
        raise ValueError("Voice approval package mismatch")
    d = {
        "schema": 1,
        "id": request_id,
        "action": "install",
        "state": "staged",
        "sha256": digest,
        "cuda": cuda,
        "expires": int(time.time()) + tickets.TTL,
        "error": "",
    }
    with tickets._lock(base):
        _free(base)
        p = _package(base, d)
        with p.open("xb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        try:
            _write(base, d)
        except BaseException:
            p.unlink(missing_ok=True)
            raise
    return status(base)


def stage_remove(root, request_id):
    base = tickets._base(root)
    if not re.fullmatch("[a-f0-9]{32}", request_id):
        raise ValueError("Invalid request ID")
    target = tickets._plain(base / "plugins" / PLUGIN)
    if os.path.lexists(target / "private_voice_registration.json"):
        raise ValueError("Private Voice removal requires local maintenance")
    manifest = tickets._plain(target / "plugin.json").read_bytes()
    registration.validate_manifest(json.loads(manifest.decode("utf-8-sig")))
    d = {
        "schema": 1,
        "id": request_id,
        "action": "remove",
        "state": "staged",
        "sha256": hashlib.sha256(manifest).hexdigest(),
        "cuda": False,
        "expires": int(time.time()) + tickets.TTL,
        "error": "",
    }
    with tickets._lock(base):
        _free(base)
        _write(base, d)
    return status(base)


def _transition(root, request_id, old, new):
    base = tickets._base(root)
    with tickets._lock(base):
        d = _read(base)
        if (
            d is None
            or d["id"] != request_id
            or d["state"] != old
            or d["expires"] <= int(time.time())
        ):
            raise ValueError("Voice restart approval missing, used or expired")
        if tickets.status(base)["state"] in ("armed", "queued", "executing", "unavailable"):
            raise ValueError("Private Voice maintenance pending")
        d["state"] = new
        _write(base, d)


def arm_after_reply(root, request_id):
    _transition(root, request_id, "staged", "queued")


def mark_handoff(root, request_id):
    _transition(root, request_id, "queued", "handoff")


def fail(root, request_id, error):
    base = tickets._base(root)
    with tickets._lock(base):
        d = _read(base)
        if d and d["id"] == request_id and d["state"] in PENDING:
            d["state"] = "failed"
            d["error"] = error
            _write(base, d)
            _discard(base, d)


def apply_at_startup(root):
    """Called under launcher runtime_lease, before API or plugin workers exist."""
    from windows_compute_node.plugins.installer import ComputePluginInstaller

    from . import voice_restart_maintenance as restart

    base = tickets._base(root)
    if status(base).get("state") != "handoff":
        return None
    with tickets._lock(base):
        d = _read(base)
        if d is None or d["state"] != "handoff":
            return None
        if d["expires"] <= int(time.time()):
            d["state"] = "expired"
            d["error"] = "approval_expired"
            _write(base, d)
            _discard(base, d)
            return status(base)
        # Consume handoff before doing anything; even a crashed installer cannot repeat it.
        d["state"] = "executing"
        _write(base, d)
    try:
        restart._assert_startup_exclusive()
        if tickets.status(base)["state"] in ("armed", "queued", "executing", "unavailable"):
            raise ValueError("Private Voice maintenance pending")
        installer = ComputePluginInstaller(plugin_root=base / "plugins")
        if d["action"] == "install":
            p = _package(base, d)
            if (
                not p.is_file()
                or p.stat().st_nlink != 1
                or hashlib.sha256(p.read_bytes()).hexdigest() != d["sha256"]
            ):
                raise ValueError("Staged Voice package changed")
            registration.validate_archive(p)
            if os.path.lexists(base / "plugins" / PLUGIN):
                raise ValueError("Voice plugin already exists")
            registration.prepare_stopped_runtime(
                base,
                approved=True,
                node_stopped=True,
                license_ack=assets.RELEASE_ACK,
                cuda=d["cuda"],
                local_folder=registration.local_release_folder(cuda=d["cuda"]),
            )
            installer.install(p, voice_approved=True)
        else:
            target = tickets._plain(base / "plugins" / PLUGIN)
            if os.path.lexists(target / "private_voice_registration.json"):
                raise ValueError("Private Voice removal refused")
            manifest = tickets._plain(target / "plugin.json").read_bytes()
            if hashlib.sha256(manifest).hexdigest() != d["sha256"]:
                raise ValueError("Voice manifest changed")
            registration.validate_manifest(json.loads(manifest.decode("utf-8-sig")))
            installer.uninstall(PLUGIN)
        with tickets._lock(base):
            d["state"] = "completed"
            _write(base, d)
            _discard(base, d)
    except Exception:
        LOG.exception("Regular Voice maintenance failed; no automatic retry")
        fail(base, d["id"], "maintenance_failed")
    return status(base)


def watch(root, restart, stop_event, interval=1.0):
    while not stop_event.wait(interval):
        d = status(root)
        if d.get("state") == "queued":
            if d["expires"] <= int(time.time()) or tickets.status(root)["state"] in (
                "armed",
                "queued",
                "executing",
                "unavailable",
            ):
                fail(root, d["id"], "approval_expired_or_conflicting")
                continue
            try:
                restart(d["id"])
            except Exception:
                LOG.exception("Regular Voice restart failed")
                fail(root, d["id"], "restart_failed")
                if not stop_event.is_set():
                    continue
            return


def start_watcher(root, restart, stop_event):
    import threading

    thread = threading.Thread(
        target=watch, args=(root, restart, stop_event), daemon=True, name="voice-release-restart"
    )
    thread.start()
    return thread
