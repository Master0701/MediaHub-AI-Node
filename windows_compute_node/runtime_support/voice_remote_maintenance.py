"""Opt-in remote request, local offline execution of prepared private Voice stores.

No network downloads, arbitrary paths from the client, auto-shutdown, or public
installation. A local operator arms one exact action and approves it again offline.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import stat
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path

CANDIDATE_SHA256 = "a6abb78c0bd6c1b967a793910faa4ba204b7bfc4c0fa72d5338e04fcb8103833"
TICKET = "voice-maintenance-request.json"
LOCK = ".voice-maintenance-request.lock"
TTL = 900
ACTIONS = ("activate", "deactivate")
STATES = ("armed", "queued", "executing", "completed", "failed", "cancelled")


def _plain(p, missing=False):
    p = Path(os.path.abspath(p))
    for q in reversed((p, *p.parents)):
        try:
            info = q.lstat()
        except FileNotFoundError:
            if missing and q == p:
                continue
            raise
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError("Linked maintenance path")
    return p


def _base(root):
    p = _plain(root)
    if not p.is_dir():
        raise ValueError("Existing Node runtime directory required")
    return p


@contextmanager
def _lock(base):
    p = _plain(base / LOCK, missing=True)
    with p.open("x", encoding="ascii") as f:
        f.write("voice maintenance request\n")
    try:
        yield
    finally:
        p.unlink()


def _read(base):
    p = _plain(base / TICKET, missing=True)
    if not p.exists():
        return None
    if not p.is_file() or p.stat().st_nlink != 1 or p.stat().st_size > 8192:
        raise ValueError("Invalid request file")
    d = json.loads(p.read_text(encoding="utf-8"))
    if (
        not isinstance(d, dict)
        or set(d) != {"schema", "id", "action", "sha256", "state", "expires"}
        or type(d["schema"]) is not int
        or d["schema"] != 1
        or not isinstance(d["id"], str)
        or not re.fullmatch("[a-f0-9]{32}", d["id"])
        or d["action"] not in ACTIONS
        or d["sha256"] != CANDIDATE_SHA256
        or d["state"] not in STATES
        or type(d["expires"]) is not int
    ):
        raise ValueError("Invalid maintenance request")
    return d


def _write(base, doc):
    # Caller holds the request lock. No backup files; use a short-lived exclusive
    # temporary file, removed even on failure. Never follow a link at either path.
    p = _plain(base / TICKET, missing=True)
    tmp = _plain(base / (".voice-request-" + secrets.token_hex(8)), missing=True)
    created = False
    try:
        with tmp.open("x", encoding="utf-8") as f:
            created = True
            json.dump(doc, f, separators=(",", ":"))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, p)
    finally:
        if created:
            tmp.unlink(missing_ok=True)


def _view(doc):
    if doc is None:
        return {"state": "disabled", "request_enabled": False}
    result = dict(doc)
    if result["state"] in ("armed", "queued") and result["expires"] <= int(time.time()):
        result["state"] = "expired"
    result["request_enabled"] = result["state"] == "armed"
    return result


def status(root):
    try:
        return _view(_read(_base(root)))
    except (OSError, ValueError):
        return {"state": "unavailable", "request_enabled": False}


def arm(root, action, *, approved=False):
    if approved is not True or action not in ACTIONS:
        raise ValueError("Explicit local approval required")
    base = _base(root)
    with _lock(base):
        old = _view(_read(base))
        if old["state"] in ("armed", "queued", "executing"):
            raise ValueError("Existing request must be resolved first")
        doc = {
            "schema": 1,
            "id": secrets.token_hex(16),
            "action": action,
            "sha256": CANDIDATE_SHA256,
            "state": "armed",
            "expires": int(time.time()) + TTL,
        }
        _write(base, doc)
        return _view(doc)


def queue(root, request):
    # Exact, pre-armed operation only. No path, URL, shell command or model input.
    if (
        not isinstance(request, dict)
        or set(request) != {"id", "action", "sha256", "confirmed"}
        or request["confirmed"] is not True
    ):
        raise ValueError("Explicit request confirmation required")
    base = _base(root)
    with _lock(base):
        doc = _read(base)
        if _view(doc)["state"] != "armed" or any(
            request[k] != doc[k] for k in ("id", "action", "sha256")
        ):
            raise ValueError("Request expired, used, or mismatched")
        doc["state"] = "queued"
        _write(base, doc)
        return _view(doc)


def cancel(root, *, approved=False):
    if approved is not True:
        raise ValueError("Explicit local approval required")
    base = _base(root)
    with _lock(base):
        doc = _read(base)
        if doc is None or doc["state"] not in ("armed", "queued"):
            raise ValueError("No cancellable request")
        doc["state"] = "cancelled"
        _write(base, doc)
        return _view(doc)


def _assert_stopped():
    # Conservative local Windows check, never trust a client-supplied flag.
    # The operator must also keep exclusive control of Node startup while applying.
    if os.name != "nt":
        raise ValueError("Windows offline maintenance only")
    command = (
        "$ErrorActionPreference='Stop'; $p=@(Get-CimInstance Win32_Process | Where-Object { "
        "($_.Name -ieq 'MediaHub-Compute-Node.exe') -or "
        "($_.Name -match '^python(w)?(\\.exe)?$' -and $_.ProcessId -ne "
        + str(os.getpid())
        + " -and ($_.CommandLine -match 'windows_compute_node|MediaHub-Compute-Node')) }); "
        "if($p.Count -gt 0){exit 7}; exit 0"
    )
    ps = (
        Path(os.environ.get("SystemRoot", r"C:\Windows"))
        / "System32/WindowsPowerShell/v1.0/powershell.exe"
    )
    cp = subprocess.run(
        [str(ps), "-NoProfile", "-NonInteractive", "-Command", command],
        capture_output=True,
        timeout=30,
        check=False,
    )
    if cp.returncode != 0:
        raise ValueError("Node running or process status unavailable; stop all Nodes first")


def apply(root, request_id, *, approved=False, candidate=None):
    return _apply(
        root, request_id, approved=approved, candidate=candidate, assert_stopped=_assert_stopped
    )


def _apply(root, request_id, *, approved, candidate, assert_stopped):
    # The existing offline CLI keeps its original process check. The trusted
    # launcher uses a separate pre-API startup check; no HTTP-supplied flag.
    if approved is not True:
        raise ValueError("Explicit local offline approval required")
    assert_stopped()
    base = _base(root)
    with _lock(base):
        doc = _read(base)
        if _view(doc)["state"] != "queued" or doc["id"] != request_id:
            raise ValueError("No matching queued request")
        from windows_compute_node.plugins.installer import ComputePluginInstaller
        from windows_compute_node.runtime_support import voice_lifecycle as life
        from windows_compute_node.runtime_support import voice_models as models

        managed = _plain(base / "private_python" / life.PYTHON_FOLDER / "python.exe")
        plugin_root = _plain(base / "plugins")
        if not managed.is_file() or not plugin_root.is_dir():
            raise ValueError("Existing prepared runtime and plugins required")
        if doc["action"] == "activate":
            if candidate is None:
                raise ValueError("Select the existing local candidate package")
            candidate = _plain(candidate)
            if not candidate.is_file() or candidate.stat().st_size > 16 * 1024 * 1024:
                raise ValueError("Invalid candidate package")
            with candidate.open("rb") as f:
                if hashlib.file_digest(f, "sha256").hexdigest() != doc["sha256"]:
                    raise ValueError("Candidate SHA256 mismatch")
        elif candidate is not None:
            raise ValueError("Deactivation needs no package")
        assert_stopped()
        doc["state"] = "executing"
        _write(base, doc)
        try:
            installer = ComputePluginInstaller(plugin_root=plugin_root)
            options = dict(
                package_sha256=doc["sha256"],
                runtime_root=base,
                managed_python=managed,
                approved=True,
                node_stopped=True,
                license_ack=models.ACK,
            )
            if doc["action"] == "activate":
                result = installer.activate_prepared_voice_dev(candidate, **options)
                if result.get("registered") is not True:
                    raise RuntimeError("Registration not confirmed")
            else:
                result = installer.deactivate_voice_dev_local(**options)
                if result.get("unregistered") is not True:
                    raise RuntimeError("Removal not confirmed")
        except Exception:
            doc["state"] = "failed"
            _write(base, doc)
            raise
        doc["state"] = "completed"
        _write(base, doc)
        return {"request": _view(doc), "result": result, "node_started": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("status", "arm", "cancel", "apply"))
    parser.add_argument("--runtime", required=True, type=Path)
    parser.add_argument("--action", choices=ACTIONS)
    parser.add_argument("--id")
    parser.add_argument("--candidate", type=Path)
    parser.add_argument("--approve-private-maintenance", action="store_true")
    parser.add_argument(
        "--automatic-restart",
        action="store_true",
        help="Locally authorise a single automatic restart and exact prepared candidate",
    )
    args = parser.parse_args()
    if args.automatic_restart and args.command != "arm":
        parser.error("--automatic-restart requires arm")
    if args.command == "status":
        from windows_compute_node.runtime_support import voice_restart_maintenance

        result = voice_restart_maintenance.status(args.runtime)
    elif args.command == "arm":
        if args.automatic_restart:
            from windows_compute_node.runtime_support import voice_restart_maintenance

            result = voice_restart_maintenance.arm(
                args.runtime,
                args.action,
                approved=args.approve_private_maintenance,
                candidate=args.candidate,
            )
        else:
            result = arm(args.runtime, args.action, approved=args.approve_private_maintenance)
    elif args.command == "cancel":
        result = cancel(args.runtime, approved=args.approve_private_maintenance)
    else:
        result = apply(
            args.runtime,
            args.id,
            approved=args.approve_private_maintenance,
            candidate=args.candidate,
        )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
