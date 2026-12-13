"""Trusted local DEV orchestration. Never a public/remote install endpoint."""

import os
import re
from contextlib import contextmanager
from pathlib import Path

from . import voice_lifecycle as life
from . import voice_models as models
from . import voice_private_registration as registration
from . import voice_runtime as runtime
from . import voice_tool_manager as manager


def _selection(cuda, voice):
    if type(cuda) is not bool or voice not in ("jarvis-high", "jarvis-medium"):
        raise ValueError("Explicit CPU/CUDA and Jarvis voice selection required")
    plan = manager.installation_plan(cuda=cuda)
    plan.update(
        preferred_voice=voice,
        preferred_voice_applied=False,
        individual_model_install=False,
        action="prepare_private_bundle",
    )
    return plan


def _approval(approved, node_stopped):
    if approved is not True or node_stopped is not True:
        raise ValueError("Explicit approval and stopped Node required")


def _emit(events, callback, stage):
    events.append(stage)
    if callback is not None:
        try:
            callback(stage)
        except Exception:
            # Progress is informational; never interrupt lifecycle transactions.
            pass


def prepare_local(
    installer,
    package_path,
    *,
    runtime_root,
    managed_python,
    archives,
    sources,
    cuda,
    voice,
    approved=False,
    node_stopped=False,
    license_ack=None,
    cuda_wheels=None,
    cuda_ack=None,
    progress=None,
    model_groups=None,
):
    plan = _selection(cuda, voice)
    if model_groups is not None:
        selected = models.selected_assets(model_groups)
        if voice not in model_groups:
            raise ValueError("Preferred voice must be included in selection")
        plan.update(
            models=list(selected.values()),
            model_bytes=sum(v["bytes"] for v in selected.values()),
            model_groups=list(model_groups),
            individual_model_install=True,
        )
    _approval(approved, node_stopped)
    if license_ack != models.ACK:
        raise ValueError("Private model acknowledgement required")
    if cuda:
        if not isinstance(cuda_wheels, dict) or not cuda_wheels or cuda_ack != runtime.CUDA_ACK:
            raise ValueError("Explicit CUDA wheel inputs and acknowledgement required")
    elif cuda_wheels is not None or cuda_ack is not None:
        raise ValueError("CUDA inputs not allowed in CPU mode")
    events = []
    _emit(events, progress, "preparing_private_bundle")
    try:
        options = {} if model_groups is None else {"model_groups": model_groups}
        result = installer.prepare_voice_dev_bundle(
            package_path,
            runtime_root=runtime_root,
            managed_python=managed_python,
            archives=archives,
            sources=sources,
            approved=True,
            node_stopped=True,
            license_ack=license_ack,
            cuda_wheels=cuda_wheels,
            cuda_ack=cuda_ack,
            **options,
        )
    except Exception:
        _emit(events, progress, "failed")
        raise
    _emit(events, progress, "prepared_not_activated")
    return {"plan": plan, "result": result, "events": events, "production_ready": False}


def removal_preview(runtime_root):
    status = manager.inventory(runtime_root, verify_ownership=True)
    return {
        "status": status,
        "action": "release_private_bundle",
        "requires_confirmation": True,
        "requires_stopped_node": True,
        "individual_model_removal": False,
        "note": "Existing lifecycle rechecks owners, binding and file snapshots before removal.",
    }


def release_local(
    installer,
    *,
    runtime_root,
    approved=False,
    node_stopped=False,
    remove_unused=False,
    progress=None,
):
    _approval(approved, node_stopped)
    if type(remove_unused) is not bool:
        raise ValueError("Explicit retention policy required")
    events = []
    _emit(events, progress, "releasing_private_reference")
    try:
        result = installer.release_voice_dev_bundle(
            runtime_root=runtime_root, approved=True, node_stopped=True, remove_unused=remove_unused
        )
    except Exception:
        _emit(events, progress, "failed")
        raise
    _emit(events, progress, "release_completed")
    return {"result": result, "events": events, "production_ready": False}


# VA-008e: compose existing local DEV lifecycle operations. This is intentionally
# not an HTTP endpoint. The caller must own exclusive stopped-node maintenance.
# Runtime/model stores are retained even on failure, never silently deleted.


class VoiceMaintenanceError(RuntimeError):
    """The operation failed; recovery_required indicates unresolved local state."""

    def __init__(self, message, *, recovery_required=False):
        super().__init__(message)
        self.recovery_required = recovery_required


def _maintenance_context(installer, runtime_root, approved, node_stopped, license_ack):
    _approval(approved, node_stopped)
    if license_ack != models.ACK:
        raise ValueError("Private model acknowledgement required")
    base = life._base(runtime_root)
    root = runtime._plain(installer.plugin_root)
    if root != base / "plugins" or any(
        os.path.lexists(base / name) for name in ("voice_reviewed_runtime", "voice_assets.json")
    ):
        raise ValueError("Dedicated local runtime without legacy Voice assets required")
    if any(
        os.path.lexists(p)
        for p in (
            base / ".voice-managed.lock",
            base / life.RUNTIME / ".voice-runtime-install.lock",
            base / life.MODELS / ".model-install.lock",
        )
    ):
        raise ValueError("Voice maintenance already active")
    return base, runtime._plain(root / registration.PLUGIN, missing=True)


@contextmanager
def _maintenance_lock(base):
    # Serializes these composite calls. Legacy primitive operations still require
    # the same exclusive offline maintenance contract from the caller.
    lock = runtime._plain(base / ".voice-local-maintenance.lock", missing=True)
    with lock.open("x", encoding="ascii") as handle:
        handle.write("stopped-node local maintenance\n")
    try:
        yield
    finally:
        lock.unlink()


def _candidate(installer, package_path, package_sha256):
    if not isinstance(package_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", package_sha256):
        raise ValueError("Explicit candidate SHA256 required")
    path = runtime._plain(Path(package_path))
    if (
        not path.is_file()
        or path.stat().st_size > 16 * 1024 * 1024
        or registration._digest(path) != package_sha256
    ):
        raise ValueError("Candidate SHA256 mismatch")
    registration._manifest(installer.inspect_package(path))
    registration._dependencies(installer.plugin_root)
    return path


def _python(base, managed_python):
    path = runtime._plain(Path(managed_python))
    if (
        path != runtime._plain(base / "private_python" / life.PYTHON_FOLDER / "python.exe")
        or not path.is_file()
    ):
        raise ValueError("Shared Python path mismatch")
    return path


def _activate(installer, base, target, package, sha, managed):
    opts = dict(runtime_root=base, approved=True, node_stopped=True)
    bind_opts = dict(opts, managed_python=managed, license_ack=models.ACK)
    if os.path.lexists(target):
        if registration.verify_registration(target)["package_sha256"] != sha:
            raise ValueError("Existing Voice plugin must not be overwritten")
        return {
            "status": "already_registered",
            "registered": True,
            "runtime_retained": True,
            "production_ready": False,
            "capture_started": False,
        }
    doc = life._read(base)
    if doc is None or life.OWNER not in doc["owners"]:
        raise ValueError("Prepare the private bundle and its owner reference first")
    was_bound = life._active(base)
    try:
        installer.bind_voice_dev_bundle(**bind_opts)
        result = installer.register_voice_private_candidate(
            package, package_sha256=sha, **bind_opts
        )
        if (
            result.get("registered") is not True
            or registration.verify_registration(target)["package_sha256"] != sha
        ):
            raise ValueError("Private registration not verified")
    except Exception as exc:
        # Do not remove an unexpected plugin or clear another caller's binding.
        try:
            if os.path.lexists(target):
                raise ValueError("Plugin directory remains; inspect registration before recovery")
            if not was_bound and life._active(base):
                installer.unbind_voice_dev_bundle(**opts)
            if life._active(base) != was_bound:
                raise ValueError("Original binding state not restored")
        except Exception as recovery:
            raise VoiceMaintenanceError(
                f"Activation failed: {exc}; recovery: {recovery}", recovery_required=True
            ) from exc
        raise VoiceMaintenanceError(
            f"Activation failed; previous binding restored; prepared stores retained: {exc}"
        ) from exc
    return {
        "status": "registered_for_next_start",
        "registered": True,
        "runtime_retained": True,
        "production_ready": False,
        "capture_started": False,
    }


def activate_prepared_local(
    installer,
    package_path,
    *,
    package_sha256,
    runtime_root,
    managed_python,
    approved=False,
    node_stopped=False,
    license_ack=None,
):
    """Use previously prepared verified stores without another runtime installation."""
    base, target = _maintenance_context(
        installer, runtime_root, approved, node_stopped, license_ack
    )
    with _maintenance_lock(base):
        package = _candidate(installer, package_path, package_sha256)
        managed = _python(base, managed_python)
        return _activate(installer, base, target, package, package_sha256, managed)


def install_local(
    installer,
    package_path,
    *,
    package_sha256,
    runtime_root,
    managed_python,
    archives,
    sources,
    cuda,
    voice,
    approved=False,
    node_stopped=False,
    license_ack=None,
    cuda_wheels=None,
    cuda_ack=None,
    model_groups=None,
    progress=None,
):
    """Prepare, bind and register a private candidate; never starts the Node.

    Preparation failures retain any already-created verified stores for retry.
    An existing registration is never replaced. For prepared stores use
    activate_prepared_local instead of invoking preparation again.
    """
    base, target = _maintenance_context(
        installer, runtime_root, approved, node_stopped, license_ack
    )
    with _maintenance_lock(base):
        package = _candidate(installer, package_path, package_sha256)
        managed = _python(base, managed_python)
        if os.path.lexists(target) or life._active(base):
            raise ValueError(
                'Existing registration or activation: use prepared-store activation or ex'
                'plicit removal'
            )
        prepared = prepare_local(
            installer,
            package,
            runtime_root=base,
            managed_python=managed,
            archives=archives,
            sources=sources,
            cuda=cuda,
            voice=voice,
            approved=True,
            node_stopped=True,
            license_ack=license_ack,
            cuda_wheels=cuda_wheels,
            cuda_ack=cuda_ack,
            model_groups=model_groups,
            progress=progress,
        )
        result = _activate(installer, base, target, package, package_sha256, managed)
        return {
            "preparation": prepared,
            "registration": result,
            "production_ready": False,
            "preferred_voice_applied": False,
            "node_started": False,
        }


def deactivate_local(
    installer,
    *,
    runtime_root,
    managed_python,
    package_sha256,
    approved=False,
    node_stopped=False,
    license_ack=None,
):
    """Unbind and unregister exact private package; retain stores and owner.

    Store/owner release remains the separate existing confirmed operation.
    If removal fails before changing the package, restore its previous binding.
    A partly deleted/unrecognized package is never reactivated automatically.
    """
    base, target = _maintenance_context(
        installer, runtime_root, approved, node_stopped, license_ack
    )
    with _maintenance_lock(base):
        managed = _python(base, managed_python)
        if not isinstance(package_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", package_sha256):
            raise ValueError("Explicit installed candidate SHA256 required")
        if not os.path.lexists(target):
            if life._active(base):
                raise ValueError("Active binding without plugin; manual review required")
            return {
                "status": "already_unregistered",
                "unregistered": True,
                "runtime_retained": True,
                "owner_reference_retained": life.OWNER
                in (life._read(base) or {}).get("owners", []),
                "production_ready": False,
            }
        original = registration._verify_files(target)
        if original["package_sha256"] != package_sha256:
            raise ValueError("Installed candidate SHA256 mismatch")
        was_bound = life._active(base)
        if was_bound:
            registration.verify_registration(target)
        opts = dict(runtime_root=base, approved=True, node_stopped=True)
        try:
            installer.unbind_voice_dev_bundle(**opts)
            result = installer.unregister_voice_private_candidate(**opts)
            if (
                result.get("unregistered") is not True
                or os.path.lexists(target)
                or life._active(base)
            ):
                raise ValueError("Unregistration not verified")
        except Exception as exc:
            try:
                if not os.path.lexists(target) or registration._verify_files(target) != original:
                    raise ValueError("Package missing or changed; no automatic reactivation")
                if was_bound and not life._active(base):
                    installer.bind_voice_dev_bundle(
                        **opts, managed_python=managed, license_ack=license_ack
                    )
                    registration.verify_registration(target)
                if life._active(base) != was_bound:
                    raise ValueError("Original binding state not restored")
            except Exception as recovery:
                raise VoiceMaintenanceError(
                    f"Removal failed: {exc}; recovery: {recovery}", recovery_required=True
                ) from exc
            raise VoiceMaintenanceError(
                f"Removal failed; previous registration retained: {exc}"
            ) from exc
        return {
            "status": "unregistered_stores_retained",
            "unregistered": True,
            "runtime_retained": True,
            "owner_reference_retained": life.OWNER in (life._read(base) or {}).get("owners", []),
            "production_ready": False,
        }
