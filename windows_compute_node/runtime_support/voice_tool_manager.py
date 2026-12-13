"""Local DEV inventory and planning on top of existing Voice lifecycle.
No network, executable launch, activation or write operations. Not an HTTP API.
"""

import json
import os

from . import voice_lifecycle as life
from . import voice_models as models
from . import voice_runtime as runtime
from . import voice_tool_download as tools


def _status(path, expected):
    try:
        path = runtime._plain(path, missing=True)
        if not path.exists():
            return "missing"
        if not path.is_file() or path.stat().st_size > 32768:
            return "invalid_receipt"
        return (
            "receipt_matches"
            if json.loads(path.read_text(encoding="utf-8")) == expected
            else "invalid_receipt"
        )
    except (OSError, ValueError, RuntimeError):
        return "invalid_receipt"


def inventory(base, *, verify_ownership=False):
    """Explicit local inspection, never a claim of inference or GPU availability."""
    if type(verify_ownership) is not bool:
        raise ValueError("Explicit ownership inspection policy required")
    base = life._base(base)
    managed = base / "private_python" / life.PYTHON_FOLDER / "python.exe"
    runtime._plain(managed, missing=True)
    busy = any(
        os.path.lexists(p)
        for p in (
            base / ".voice-managed.lock",
            base / life.RUNTIME / ".voice-runtime-install.lock",
            base / life.MODELS / ".model-install.lock",
        )
    )
    result = {
        "scope": models.ACK,
        "production_ready": False,
        "health_verified": False,
        "busy": busy,
        "python_present": managed.is_file(),
        "owners": None,
        "bound": None,
        "profiles": {},
        "models": [],
        "ownership": {},
        "errors": [],
    }
    if busy:
        return result
    scope = models.ACK
    try:
        doc = life._read(base)
        if doc is not None:
            scope = doc["scope"]
            result["scope"] = scope
        result["owners"] = [] if doc is None else doc["owners"]
        result["bound"] = life._active(base)
        for name in (life.RUNTIME, life.MODELS):
            snap = None if doc is None else doc["snapshots"][name]
            state = "not_owned" if snap is None else "not_checked"
            if verify_ownership and snap is not None:
                try:
                    state = (
                        "snapshot_matches"
                        if life._snapshot(base / name) == snap
                        else "changed_or_untracked"
                    )
                except (OSError, ValueError):
                    state = "missing_or_unsafe"
            result["ownership"][name] = state
    except (OSError, ValueError, RuntimeError) as exc:
        result["errors"].append(str(exc))
    specs = life._runtime_specs(scope)
    runtime_scope = life._runtime_scope(scope)
    for key, kind, folder, marker, expected in (
        (
            "voice-piper",
            "piper",
            "venv",
            "runtime_receipt.json",
            runtime._marker("piper", managed, specs["piper"], runtime_scope),
        ),
        (
            "voice-wake",
            "wake",
            "venv",
            "runtime_receipt.json",
            runtime._marker("wake", managed, specs["wake"], runtime_scope),
        ),
        (
            "voice-piper-cuda-addon",
            "piper",
            "venv_cuda",
            "cuda_runtime_receipt.json",
            runtime._cuda_receipt(managed, runtime_scope, specs),
        ),
    ):
        root = base / life.RUNTIME / kind
        receipt = _status(root / marker, expected)
        try:
            present = runtime._plain(root / folder / "Scripts/python.exe", missing=True).is_file()
        except (OSError, ValueError):
            present = False
        result["profiles"][key] = {
            "receipt": receipt,
            "python_present": present,
            "health_verified": False,
            "installed_verified": False,
        }
    for spec in models.ASSETS:
        key = models._key(spec)
        try:
            path = runtime._plain(base / life.MODELS / key, missing=True)
            if not path.exists():
                state = "missing"
            else:
                models._verify(path, spec)
                state = "verified_file"
        except (OSError, ValueError, RuntimeError):
            state = "invalid_or_unsafe"
        result["models"].append({"key": key, "status": state})
    return result


def installation_plan(*, cuda=False):
    """The existing bundle installer requires both CPU and wake even without wake activation."""
    if type(cuda) is not bool:
        raise ValueError("Explicit CPU/CUDA selection required")
    plan = tools.plan(cuda=cuda, wake=True)
    plan["mode"] = "cuda" if cuda else "cpu"
    plan["models"] = [dict(x) for x in models.ASSETS]
    plan["package_bytes"] = sum(x["package_bytes"] for x in plan["packages"])
    plan["model_bytes"] = sum(x["bytes"] for x in plan["models"])
    plan["production_install_enabled"] = False
    plan["blocked_reasons"] = [
        "production_plugin_registration_pending",
        "model_rights_review_pending",
        "runtime_release_review_pending",
    ]
    plan["requires_confirmation"] = True
    plan["requires_stopped_node_for_private_install"] = True
    plan["cuda_requires_fresh_managed_root_if_cpu_only"] = cuda
    return plan
