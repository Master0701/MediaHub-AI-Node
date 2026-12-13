"""One-shot, locally authorised private Voice maintenance at Node startup.

The remote client supplies only the existing ticket ID/action/hash. It cannot
select files, change the approval, or request arbitrary restarts. The normal
Node launcher holds a runtime-specific Windows mutex for its entire lifetime.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import secrets
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from windows_compute_node.runtime_support import voice_remote_maintenance as tickets

AUTO = "voice-maintenance-auto.json"
LOG = logging.getLogger(__name__)


def _candidate(path):
    p = tickets._plain(path)
    if not p.is_file() or p.stat().st_nlink != 1 or p.stat().st_size > 16 * 1024 * 1024:
        raise ValueError("Invalid local candidate")
    with p.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != tickets.CANDIDATE_SHA256:
            raise ValueError("Candidate SHA256 mismatch")
    return p


def _receipt(root, doc):
    if not doc or doc.get("state") not in ("armed", "queued"):
        return None
    p = tickets._plain(root / AUTO, missing=True)
    if not p.exists():
        return None
    if not p.is_file() or p.stat().st_nlink != 1 or p.stat().st_size > 16384:
        raise ValueError("Unsafe automatic approval file")
    data = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or set(data) != {"id", "action", "sha256", "candidate", "ready"}:
        raise ValueError("Invalid automatic approval")
    if any(data[k] != doc[k] for k in ("id", "action", "sha256")):
        return None
    if type(data["ready"]) is not bool:
        raise ValueError("Invalid handoff state")
    if doc["action"] == "activate":
        if not isinstance(data["candidate"], str) or not Path(data["candidate"]).is_absolute():
            raise ValueError("Invalid local candidate path")
    elif data["candidate"] is not None:
        raise ValueError("Unexpected candidate")
    return data


def status(root, doc=None):
    """Return safe ticket metadata only; never reveal the local candidate path."""
    doc = dict(tickets.status(root) if doc is None else doc)
    try:
        enabled = _receipt(tickets._base(root), doc) is not None
    except (OSError, ValueError, KeyError, TypeError):
        enabled = False
    doc["auto_restart_approved"] = enabled
    return doc


def arm(root, action, *, approved=False, candidate=None):
    if approved is not True or action not in tickets.ACTIONS:
        raise ValueError("Explicit local automatic maintenance approval required")
    if action == "activate":
        if candidate is None:
            raise ValueError("Select the existing local candidate")
        candidate = str(_candidate(candidate))
    elif candidate is not None:
        raise ValueError("Deactivation needs no candidate")
    base = tickets._base(root)
    with tickets._lock(base):
        old = tickets._view(tickets._read(base))
        if old["state"] in ("armed", "queued", "executing"):
            raise ValueError("Existing request must be resolved first")
        doc = {
            "schema": 1,
            "id": secrets.token_hex(16),
            "action": action,
            "sha256": tickets.CANDIDATE_SHA256,
            "state": "armed",
            "expires": int(time.time()) + tickets.TTL,
        }
        _write_receipt(
            base,
            {
                **{k: doc[k] for k in ("id", "action", "sha256")},
                "candidate": candidate,
                "ready": False,
            },
        )
        # Until the ticket is written, the new receipt cannot match anything.
        tickets._write(base, doc)
    return status(base)


def _write_receipt(base, data):
    p = tickets._plain(base / AUTO, missing=True)
    if p.exists() and (not p.is_file() or p.stat().st_nlink != 1):
        raise ValueError("Unsafe automatic approval file")
    tmp = tickets._plain(base / (".voice-auto-" + secrets.token_hex(8)), missing=True)
    created = False
    try:
        with tmp.open("x", encoding="utf-8") as f:
            created = True
            json.dump(data, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, p)
    finally:
        if created:
            tmp.unlink(missing_ok=True)


def mark_handoff(root, request_id):
    """Called by the launcher only after shutdown_plugins has succeeded."""
    base = tickets._base(root)
    with tickets._lock(base):
        doc = tickets._view(tickets._read(base))
        if doc["state"] != "queued" or doc["id"] != request_id:
            raise ValueError("Queued request no longer valid")
        receipt = _receipt(base, doc)
        if receipt is None:
            raise ValueError("Automatic approval no longer valid")
        receipt["ready"] = True
        _write_receipt(base, receipt)


@contextmanager
def runtime_lease(root, timeout_ms=45000):
    """Windows kernel mutex, automatically released even on process exit.

    This is used by *all* starts of the updated launcher, not just maintenance.
    Old launchers are additionally detected by the process inventory below.
    """
    if os.name != "nt":
        raise RuntimeError("Windows launcher only")
    import ctypes
    from ctypes import wintypes

    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    k.CreateMutexW.restype = wintypes.HANDLE
    k.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    k.WaitForSingleObject.restype = wintypes.DWORD
    k.ReleaseMutex.argtypes = [wintypes.HANDLE]
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    root = tickets._base(root)
    key = hashlib.sha256(os.path.normcase(str(root)).encode("utf-8")).hexdigest()
    handle = k.CreateMutexW(None, False, "Global\\MediaHubComputeNode-" + key)
    if not handle:
        raise OSError(ctypes.get_last_error(), "Cannot create Node startup mutex")
    acquired = False
    try:
        result = k.WaitForSingleObject(handle, timeout_ms)
        if result not in (0, 0x80):
            raise RuntimeError("Another Node owns this runtime or lock unavailable")
        acquired = True
        yield
    finally:
        if acquired:
            k.ReleaseMutex(handle)
        k.CloseHandle(handle)


def _process_rows():
    ps = (
        Path(os.environ.get("SystemRoot", r"C:\Windows"))
        / "System32/WindowsPowerShell/v1.0/powershell.exe"
    )
    command = (
        "$ErrorActionPreference='Stop'; [Console]::OutputEncoding=New-Object System.Text."
        'UTF8Encoding($false); $p=@(Get-CimInstance Win32_Process | '
        "Where-Object { $_.Name -ieq 'MediaHub-Compute-Node.exe' -or "
        "$_.Name -match '^python(w)?(\\.exe)?$' -or $_.ProcessId -eq " + str(os.getpid()) + " }); "
        'ConvertTo-Json -InputObject @($p | Select-Object ProcessId,ParentProcessId,Name,'
        'ExecutablePath,CommandLine) -Compress'
    )
    cp = subprocess.run(
        [str(ps), "-NoProfile", "-NonInteractive", "-Command", command],
        capture_output=True,
        timeout=25,
        check=True,
    )
    rows = json.loads(cp.stdout.decode("utf-8-sig"))
    if not isinstance(rows, list):
        raise ValueError("Invalid process inventory")
    return rows


def _other_nodes(rows, pid, exe, frozen):
    own = [r for r in rows if r.get("ProcessId") == pid]
    if len(own) != 1:
        raise ValueError("Current process missing from inventory")
    ignore = {pid}
    # A one-file PyInstaller EXE has a bootstrap parent waiting on its child.
    # Exclude only the direct parent of the running child, with the exact same
    # executable path and command line. Never exclude an arbitrary PID from a request.
    if frozen:
        def normalize(p):
            return os.path.normcase(os.path.abspath(p)).casefold()

        for r in rows:
            if (
                r.get("ProcessId") == own[0].get("ParentProcessId")
                and isinstance(r.get("ExecutablePath"), str)
                and isinstance(own[0].get("ExecutablePath"), str)
                and normalize(r["ExecutablePath"])
                == normalize(exe)
                == normalize(own[0]["ExecutablePath"])
                and isinstance(r.get("CommandLine"), str)
                and r["CommandLine"] == own[0].get("CommandLine")
            ):
                ignore.add(r["ProcessId"])
    result = []
    for r in rows:
        if r.get("ProcessId") in ignore:
            continue
        name = str(r.get("Name", "")).lower()
        command = r.get("CommandLine")
        if name == "mediahub-compute-node.exe" or (
            re.fullmatch(r"python(w)?(\.exe)?", name)
            and (
                command is None
                or re.search("windows_compute_node|MediaHub-Compute-Node", command, re.I)
            )
        ):
            result.append(r.get("ProcessId"))
    return result


def _assert_startup_exclusive(wait_seconds=30):
    end = time.monotonic() + wait_seconds
    while True:
        if not _other_nodes(
            _process_rows(), os.getpid(), sys.executable, bool(getattr(sys, "frozen", False))
        ):
            return
        if time.monotonic() >= end:
            raise RuntimeError(
                "Other Node running or process status unavailable; maintenance refused"
            )
        time.sleep(0.5)


def apply_at_startup(root):
    """Called exclusively by main(), under runtime_lease and BEFORE any API/worker."""
    base = tickets._base(root)
    preview = status(base)
    if preview.get("state") != "queued" or not preview.get("auto_restart_approved"):
        return None
    with tickets._lock(base):
        doc = tickets._view(tickets._read(base))
        if doc["state"] != "queued":
            return None
        receipt = _receipt(base, doc)
        if receipt is None or receipt["ready"] is not True:
            return None
        # Consume one-shot auto permission before executing. A failed operation
        # cannot cause an automatic restart loop. The original ticket remains auditable.
        tickets._plain(base / AUTO).unlink()
    _assert_startup_exclusive()
    return tickets._apply(
        base,
        doc["id"],
        approved=True,
        candidate=receipt["candidate"],
        assert_stopped=lambda: _assert_startup_exclusive(0),
    )


def watch(root, restart, stop_event, interval=1.0):
    """One automatic restart request per process; no forced kill or retry loop."""
    while not stop_event.wait(interval):
        doc = status(root)
        if doc.get("state") == "queued" and doc.get("auto_restart_approved") is True:
            try:
                restart(doc["id"])
            except Exception:
                LOG.exception("Voice maintenance restart failed; local intervention required")
                # Prevent a later manual start from applying automatically after a failed drain.
                try:
                    base = tickets._base(root)
                    with tickets._lock(base):
                        current = tickets._view(tickets._read(base))
                        if (
                            current.get("id") == doc.get("id")
                            and _receipt(base, current) is not None
                        ):
                            tickets._plain(base / AUTO).unlink()
                except Exception:
                    LOG.exception("Could not revoke automatic approval; inspect ticket locally")
            return


def start_watcher(root, restart, stop_event):
    thread = threading.Thread(
        target=watch,
        args=(root, restart, stop_event),
        name="voice-maintenance-restart",
        daemon=True,
    )
    thread.start()
    return thread
