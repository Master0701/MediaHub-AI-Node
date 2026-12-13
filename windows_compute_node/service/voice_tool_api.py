"""Read-only voice management API. Never expose local paths or run installers."""

import ipaddress
import ssl
from threading import Lock

from windows_compute_node.runtime_support import voice_models as models
from windows_compute_node.runtime_support import voice_remote_maintenance as maintenance
from windows_compute_node.runtime_support import voice_restart_maintenance as auto_maintenance
from windows_compute_node.runtime_support import voice_runtime as runtime
from windows_compute_node.runtime_support import voice_tool_manager as manager

_LOCK = Lock()
PREFIX = "/voice-tools/v1/"


def report(api, mode, voice):
    if mode not in ("cpu", "cuda") or voice not in ("jarvis-high", "jarvis-medium"):
        raise ValueError("Invalid voice selection")
    status = manager.inventory(api.runtime_dir)
    plan = manager.installation_plan(cuda=mode == "cuda")
    caps = api.capabilities_info()
    gpu = [
        str(x.get("name", "NVIDIA"))[:200]
        for x in caps.get("accelerators", [])
        if x.get("detected") is True and x.get("vendor") == "NVIDIA" and x.get("kind") == "gpu"
    ]
    rows = {r["key"]: r["status"] for r in status["models"]}
    groups = []
    for key, prefix in (
        ("jarvis-high", "piper/tts/jarvis-high/"),
        ("jarvis-medium", "piper/tts/jarvis-medium/"),
        ("wake", "wake/"),
    ):
        assets = [s for s in models.ASSETS if models._key(s).startswith(prefix)]
        groups.append(
            {
                "id": key,
                "required_by_current_bundle": True,
                "selected_voice": key == voice,
                "bytes": sum(s["bytes"] for s in assets),
                "files": [
                    {
                        "key": models._key(s),
                        "sha256": s["sha256"],
                        "bytes": s["bytes"],
                        "status": rows.get(models._key(s), "not_checked"),
                    }
                    for s in assets
                ],
            }
        )
    try:
        legacy = runtime._plain(api.runtime_dir / "voice_reviewed_runtime", missing=True).is_dir()
    except (OSError, ValueError):
        legacy = None
    legacy_models = []
    if legacy is True and not status["busy"]:
        for spec in models.ASSETS:
            path = (
                api.runtime_dir
                / "voice_reviewed_runtime"
                / spec["kind"]
                / "plugin_runtimes"
                / "voice_assistant"
                / "models"
                / spec["path"]
            )
            try:
                path = runtime._plain(path, missing=True)
                if path.exists():
                    models._verify(path, spec)
                    state = "verified_file"
                else:
                    state = "missing"
            except (OSError, ValueError, RuntimeError):
                state = "invalid_or_unsafe"
            legacy_models.append({"key": models._key(spec), "status": state})
    # No raw exceptions, receipts, absolute paths, credentials or hardware identifiers.
    return {
        "schema": 1,
        "node_id": api.identity["node_id"],
        "node_type": "windows_compute",
        "mode": mode,
        "preferred_voice": voice,
        "preferred_voice_applied": False,
        "cpu_detected": caps.get("cpu", {}).get("available") is True,
        "nvidia_detected": bool(gpu),
        "nvidia_names": gpu,
        "cuda_inference_verified": False,
        "busy": status["busy"],
        "python_present": status["python_present"],
        "legacy_runtime_directory_present": legacy,
        "legacy_models": legacy_models,
        "managed_profiles": status["profiles"],
        "model_groups": groups,
        "owners": status["owners"],
        "bound": status["bound"],
        "ownership": status["ownership"],
        "inventory_errors": bool(status["errors"]),
        "packages": [
            {
                k: p[k]
                for k in (
                    "id",
                    "display_name",
                    "package_bytes",
                    "depends_on",
                    "package_sha256",
                    "rights_review",
                )
            }
            for p in plan["packages"]
        ],
        "package_bytes": plan["package_bytes"],
        "model_bytes": plan["model_bytes"],
        "prerequisites": plan["prerequisites"],
        "blocked_reasons": plan["blocked_reasons"],
        "production_install_enabled": False,
        "remote_mutation_enabled": False,
        "maintenance_request": auto_maintenance.status(api.runtime_dir),
        "individual_model_install": False,
        "individual_model_removal": False,
        "removal": {
            "requires_stopped_node": True,
            "requires_confirmation": True,
            "snapshot_verified": False,
            "allowed_now": False,
        },
    }


def handle_get(handler, path):
    # Require a token even when the general Node authentication switch is off.
    if not handler.api.token_store.validate(handler._bearer_token()):
        handler._send_json(401, {"error": "unauthorized"})
        return
    if not handler._require_auth():
        return
    parts = path[len(PREFIX) :].split("/")
    if (
        len(parts) != 2
        or parts[0] not in ("cpu", "cuda")
        or parts[1] not in ("jarvis-high", "jarvis-medium")
    ):
        handler._send_json(400, {"error": "invalid_voice_selection"})
        return
    if not _LOCK.acquire(blocking=False):
        handler._send_json(409, {"error": "voice_inventory_busy"})
        return
    try:
        payload = report(handler.api, *parts)
    except Exception:
        handler._send_json(503, {"error": "voice_inventory_unavailable"})
    else:
        handler._send_json(200, payload)
    finally:
        _LOCK.release()


def handle_post(handler, path):
    """Only a locally armed private request, never install/uninstall over HTTP."""
    if path != PREFIX + "maintenance":
        handler._send_json(404, {"error": "unknown_voice_route"})
        return
    if not handler.api.token_store.validate(handler._bearer_token()):
        handler._send_json(401, {"error": "unauthorized"})
        return
    if not handler._require_auth():
        return
    try:
        secure = (
            isinstance(handler.connection, ssl.SSLSocket)
            or ipaddress.ip_address(handler.client_address[0]).is_loopback
        )
        if not secure:
            handler._send_json(403, {"error": "https_required"})
            return
        length = int(handler.headers.get("Content-Length", "0"))
        if not 0 < length <= 2048 or handler.headers.get("Transfer-Encoding"):
            handler._send_json(400, {"error": "invalid_request_size"})
            return
        if (
            handler.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
            != "application/json"
        ):
            handler._send_json(400, {"error": "invalid_content_type"})
            return
        request = handler._read_json()
        result = maintenance.queue(handler.api.runtime_dir, request)
    except (OSError, ValueError):
        handler._send_json(409, {"error": "maintenance_request_rejected"})
        return
    handler._send_json(
        202,
        {
            "node_id": handler.api.identity["node_id"],
            "schema": 1,
            "maintenance_request": auto_maintenance.status(handler.api.runtime_dir, result),
            "executed": False,
            "public_installation_enabled": False,
        },
    )
