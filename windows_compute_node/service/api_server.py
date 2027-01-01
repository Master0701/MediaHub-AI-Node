"""Minimal HTTP API for the Windows Compute Node."""

from __future__ import annotations

import hashlib
import html as html_lib
import json
import logging
import re
import shutil
import stat
import threading
import time
import uuid
from functools import wraps
from http.server import (
    BaseHTTPRequestHandler,
    ThreadingHTTPServer,
)
from pathlib import Path
from typing import Any

from windows_compute_node.config.node_identity import (
    NodeIdentity,
)
from windows_compute_node.config.settings import (
    NodeSettings,
)
from windows_compute_node.hardware.capabilities import (
    get_capabilities,
)
from windows_compute_node.hardware.gpu_telemetry import nvidia_free_memory
from windows_compute_node.hardware.resource_manager import ResourceManager
from windows_compute_node.jobs.input_cleanup import (
    JobInputCleanup,
)
from windows_compute_node.jobs.queue import (
    JobQueue,
)
from windows_compute_node.plugins.dependency_plan import resolve
from windows_compute_node.plugins.dependency_release import ReleaseDependencies
from windows_compute_node.plugins.installer import (
    ComputePluginInstaller,
    PluginInstallError,
)
from windows_compute_node.plugins.loader import (
    ComputePluginLoader,
)
from windows_compute_node.runtime_support import voice_release_restart
from windows_compute_node.security.api_token import (
    NodeApiToken,
)
from windows_compute_node.security.pairing import (
    PairingManager,
)
from windows_compute_node.service import voice_settings_web, voice_tool_api
from windows_compute_node.service.interaktions_ki_web_service import InteraktionsKIWebService
from windows_compute_node.service.node_lifecycle import (
    LifecycleUnavailable,
    WindowsNodeActivityController,
)
from windows_compute_node.service.runtime_status import (
    ComputeNodeRuntimeStatus,
)
from windows_compute_node.version import WINDOWS_COMPUTE_NODE_VERSION
from windows_compute_node.workers.dispatcher import (
    JobDispatcher,
)
from windows_compute_node.workers.registry import (
    WorkerRegistry,
)

INTERAKTIONS_MODEL_FILES = {
    "qwen3_1_7b_q8_0": "Qwen3-1.7B-Q8_0.gguf",
    "qwen3_4b_q4_k_m": "Qwen3-4B-Q4_K_M.gguf",
    "qwen3_8b_q4_k_m": "Qwen3-8B-Q4_K_M.gguf",
    "qwen3_14b_q4_k_m": "Qwen3-14B-Q4_K_M.gguf",
}


def plugin_maintenance(method):
    @wraps(method)
    def guarded(self, *args, **kwargs):
        try:
            with self.activity.maintenance():
                return method(self, *args, **kwargs)
        except LifecycleUnavailable as exc:
            raise PluginInstallError(str(exc)) from exc

    return guarded


def resolve_speech_install_profile(plugin_id: str, requested: str | None) -> str:
    """Resolve on the target node, once, before the existing plan approval.

    Missing headers from older MediaHub clients mean auto for Speech only.
    Keep the explicit CPU/CUDA contracts and defaults of all other plugins.
    The supported GPU families mirror Speech's unchanged execution.py.
    """
    speech = plugin_id == "mediahub.speech_to_text"
    if requested is None:
        profile = "auto" if speech else "cpu"
    elif isinstance(requested, str):
        profile = requested.strip().lower()
    else:
        raise PluginInstallError("Ungueltiges Speech-Installationsprofil.")
    if speech and profile == "auto":
        for accelerator in get_capabilities().get("accelerators", []):
            if not isinstance(accelerator, dict):
                continue
            if accelerator.get("detected") is False or accelerator.get("available") is False:
                continue
            kind = str(accelerator.get("kind", "")).strip().lower()
            if kind not in {"gpu", "integrated_gpu", "discrete_gpu"}:
                continue
            families = accelerator.get("backend_family")
            if isinstance(families, str):
                families = [families]
            if isinstance(families, (list, tuple)):
                supported = any(str(item).strip().lower() == "cuda" for item in families)
            else:
                supported = "nvidia" in str(accelerator.get("vendor", "")).strip().lower()
            if supported:
                return "cuda"
        return "cpu"
    if profile not in {"cpu", "cuda"}:
        raise PluginInstallError("Ungueltiges Speech-Installationsprofil.")
    if profile == "cuda" and plugin_id not in {
        "mediahub.speech_to_text",
        "mediahub.voice_assistant",
    }:
        raise PluginInstallError("CUDA-Profil ist nur fuer Speech-to-Text oder Voice zulaessig.")
    return profile


class ComputeNodeAPI:
    def __init__(
        self,
        runtime_dir: Path,
    ) -> None:
        self.runtime_dir = Path(runtime_dir)

        self.input_cleanup = JobInputCleanup(self.runtime_dir)
        self.orphan_inputs_removed = self.input_cleanup.cleanup_orphans()

        self.identity = NodeIdentity(self.runtime_dir / "node_identity.json").load_or_create()

        self.settings = NodeSettings(self.runtime_dir / "settings.json").load()

        self.token_store = NodeApiToken(self.runtime_dir / "security" / "api_token.json")

        self.api_token = self.token_store.load_or_create()

        self.pairing = PairingManager(lifetime_seconds=600)

        self.pairing_code = self.pairing.create_code()

        self.resource_manager = ResourceManager(nvidia_free_memory)
        self.jobs = JobQueue()
        self.runtime_status = ComputeNodeRuntimeStatus()
        self.workers = WorkerRegistry()

        self.dispatcher = JobDispatcher(
            jobs=self.jobs,
            workers=self.workers,
            runtime_dir=self.runtime_dir,
            resource_manager=self.resource_manager,
        )

        self.voice_restart_available = False  # only the real Windows launcher enables this
        self._install_plans = {}
        self._install_plan_lock = threading.RLock()
        self._install_plan_dir = self.runtime_dir / "plugin_install_plans"

        self.plugin_installer = ComputePluginInstaller(
            plugin_root=(self.runtime_dir / "plugins"),
        )

        self.plugin_loader = ComputePluginLoader(
            plugin_root=(self.runtime_dir / "plugins"),
            workers=self.workers,
            capabilities_provider=(get_capabilities),
            resource_manager=self.resource_manager,
        )

        self.plugin_load_results = self.plugin_loader.load_all()
        self.interaktions_ki_web = InteraktionsKIWebService(self)

        self.activity = WindowsNodeActivityController(
            idle_timeout_seconds=900.0,
            sleep_callback=self._sleep_plugins,
            wake_callback=self._wake_plugins,
        )

        self.dispatcher.activity = self.activity

    @staticmethod
    def _check_lifecycle_errors(errors):
        if errors:
            raise RuntimeError(f"Plugin lifecycle failed: {errors}")

    def _sleep_plugins(self):
        self._check_lifecycle_errors(self.plugin_loader.sleep_all())

    def _wake_plugins(self):
        self._check_lifecycle_errors(self.plugin_loader.wake_all())

    @plugin_maintenance
    def reload_plugins(self) -> list[dict[str, Any]]:
        """Replace workers only while no dispatched job is active."""
        try:
            self.interaktions_ki_web.stop()
            self._check_lifecycle_errors(self.plugin_loader.shutdown_all())
            self._forget_interaktions_modules()
            workers = WorkerRegistry()
            loader = ComputePluginLoader(
                plugin_root=self.runtime_dir / "plugins",
                workers=workers,
                capabilities_provider=get_capabilities,
                resource_manager=self.resource_manager,
            )
            # Keep the dispatcher identity stable: an HTTP request that already
            # holds a reference cannot accidentally execute on the old registry.
            self.plugin_loader = loader
            self.workers = workers
            self.dispatcher.workers = workers
            self.plugin_load_results = loader.load_all()
            self.interaktions_ki_web.start()
        except Exception as exc:
            self.activity.mark_reload_failed()
            raise PluginInstallError(f"Plugin reload failed: {exc}") from exc
        self.activity.mark_reloaded()
        return self.plugin_load_results

    def _forget_interaktions_modules(self) -> None:
        """After shutdown, discard only modules belonging to the replaced LLM plugin."""
        import importlib
        import sys

        root = (self.runtime_dir / "plugins/mediahub.interaktions_ki").resolve()
        for name, module in list(sys.modules.items()):
            filename = getattr(module, "__file__", None)
            if not filename:
                continue
            try:
                Path(filename).resolve().relative_to(root)
            except (OSError, ValueError, TypeError):
                continue
            sys.modules.pop(name, None)
        importlib.invalidate_caches()

    def shutdown_plugins(self):
        self.activity.close_and_drain()
        self.activity.stop_watcher()
        self.interaktions_ki_web.stop()
        return self.plugin_loader.shutdown_all()

    @plugin_maintenance
    def uninstall_plugin(
        self,
        plugin_id: str,
    ) -> dict[str, Any]:
        if plugin_id == "mediahub.voice_assistant":
            target = self.plugin_installer.plugin_root / plugin_id
            if not (target / "private_voice_registration.json").exists():
                manifest_path = target / "plugin.json"
                if manifest_path.is_file():
                    voice_manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
                    if voice_manifest.get("package_stage") == "release":
                        if not self.voice_restart_available:
                            raise PluginInstallError(
                                "Regulaerer Voice-Neustart nur im Windows-Launcher verfuegbar."
                            )
                        try:
                            request = voice_release_restart.stage_remove(
                                self.runtime_dir, uuid.uuid4().hex
                            )
                        except (OSError, ValueError, RuntimeError) as exc:
                            raise PluginInstallError(str(exc)) from exc
                        return {
                            "uninstalled": False,
                            "status": "restart_pending",
                            "restart_required": True,
                            "voice_restart": request,
                            "plugins": self.plugin_load_results,
                        }
        result = self.plugin_installer.uninstall(plugin_id)

        loaded = self.reload_plugins()

        return {
            "uninstalled": True,
            "plugin": result,
            "plugins": loaded,
            "workers": self.workers.list_workers(),
        }

    def _remove_install_plan_directory(self, directory: Path) -> bool:
        """Remove only a private plan staging directory, never installed models."""
        directory = Path(directory)
        root = self._install_plan_dir
        try:
            if (
                directory.parent != root
                or not re.fullmatch(r"[0-9a-f]{32}", directory.name)
                or root.is_symlink()
                or directory.is_symlink()
                or directory.resolve().parent != root.resolve()
                or getattr(root.lstat(), "st_file_attributes", 0) & 1024
                or getattr(directory.lstat(), "st_file_attributes", 0) & 1024
            ):
                raise ValueError("Unsicherer Installationsplan-Pfad")
            shutil.rmtree(directory)
            return True
        except FileNotFoundError:
            return not directory.exists()
        except (OSError, ValueError) as exc:
            logging.getLogger(__name__).warning(
                "Installationsplan-Bereinigung fehlgeschlagen: %s: %s", directory, exc
            )
            return False

    def _cleanup_install_plans(self) -> None:
        now = time.monotonic()
        for plan_id, entry in list(self._install_plans.items()):
            if entry["expires"] <= now:
                self._install_plans.pop(plan_id, None)
                self._remove_install_plan_directory(entry["directory"])

    @staticmethod
    def _download_interaktions_ki_asset(asset: str, destination: Path) -> None:
        """Download through Windows PowerShell, without buffering large assets in RAM."""
        import base64
        import subprocess

        if not re.fullmatch(r"[A-Za-z0-9_.-]+", asset):
            raise PluginInstallError("Ungueltiger MediaHub-Tools-Assetname.")
        url = (
            "https://github.com/Master0701/MediaHub_Tools/releases/download/mediahub-tools/" + asset
        )
        import os

        # Local test inputs are never silently replaced by a remote download.
        if os.environ.get("MEDIAHUB_OFFLINE_ASSET_MANIFEST"):
            from windows_compute_node.runtime_support.local_assets import retrieve_asset

            retrieve_asset(url, destination)
            return

        # Windows PowerShell's HTTP stack succeeds on hosts where Python urllib times out.
        # Encode the command to avoid nested quote escaping and Unicode path problems.
        script = (
            "$ErrorActionPreference='Stop'; $ProgressPreference='SilentlyContinue'; "
            "[Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; "
            "Invoke-WebRequest -UseBasicParsing -Uri '" + url + "' "
            "-OutFile '" + str(destination).replace("'", "''") + "'"
        )
        encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
        try:
            result = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
                capture_output=True,
                text=True,
                timeout=3600,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            destination.unlink(missing_ok=True)
            raise PluginInstallError(
                "MediaHub-Tools-Download nicht abgeschlossen: " + asset
            ) from exc
        if result.returncode != 0 or not destination.is_file() or destination.stat().st_size == 0:
            destination.unlink(missing_ok=True)
            raise PluginInstallError(
                "MediaHub-Tools-Download fehlgeschlagen: "
                + asset
                + ": "
                + (result.stderr or result.stdout)[-700:]
            )

    def _interaktions_model_inventory(self, current):
        base = self.runtime_dir / "plugin_runtimes/interaktions_ki/models"
        rows = []
        for key, name in INTERAKTIONS_MODEL_FILES.items():
            path = base / key / name
            size = None
            try:
                for component in (base.parent.parent, base.parent, base, path.parent, path):
                    info = component.lstat()
                    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 1024:
                        raise OSError("Umgeleiteter Modellpfad")
                if stat.S_ISREG(info.st_mode) and info.st_size > 4:
                    with path.open("rb") as stream:
                        if stream.read(4) == b"GGUF":
                            size = info.st_size
            except OSError:
                pass
            rows.append(
                {
                    "id": key,
                    "name": name.removesuffix(".gguf"),
                    "present": size is not None,
                    "size_bytes": size,
                    "configured": key == current,
                }
            )
        return rows

    def interaktions_ki_model_options(self) -> dict[str, Any]:
        path = self.runtime_dir / "plugin_runtimes/interaktions_ki/launch_config.json"
        current = None
        if path.is_file():
            try:
                for component in (self.runtime_dir, path.parent.parent, path.parent, path):
                    info = component.lstat()
                    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 1024:
                        raise OSError("Umgeleitete Modellkonfiguration")
                config = json.loads(path.read_text(encoding="utf-8-sig"))
                if config.get("schema") == 1 and config.get("approved") is True:
                    model_id = config.get("model_id", "qwen3_1_7b_q8_0")
                    if (
                        isinstance(model_id, str)
                        and model_id in INTERAKTIONS_MODEL_FILES
                        and config.get("model_file", INTERAKTIONS_MODEL_FILES[model_id])
                        == INTERAKTIONS_MODEL_FILES[model_id]
                        and config.get("profile") in ("cpu", "cuda")
                    ):
                        current = model_id
            except (OSError, ValueError, TypeError, AttributeError):
                pass
        return {
            "selection_required": True,
            "configured_model": current,
            "models": self._interaktions_model_inventory(current),
        }

    @plugin_maintenance
    def remove_interaktions_model(self, model_id: str) -> dict[str, Any]:
        if not isinstance(model_id, str) or model_id not in INTERAKTIONS_MODEL_FILES:
            raise PluginInstallError("Unbekanntes Modell.")
        with self._install_plan_lock:
            base = self.runtime_dir / "plugin_runtimes/interaktions_ki"
            if (
                self._install_plans
                or (base / "pending_model.json").exists()
                or (base / "pending_model.json").is_symlink()
            ):
                raise PluginInstallError("Installationsplan oder Modellwechsel noch offen.")
            options = self.interaktions_ki_model_options()
            current = options["configured_model"]
            if current is None or current == model_id:
                raise PluginInstallError(
                    "Aktives oder nicht eindeutig bestimmbares Modell geschuetzt."
                )
            path = base / "models" / model_id / INTERAKTIONS_MODEL_FILES[model_id]
            for component in (
                self.runtime_dir,
                base.parent,
                base,
                base / "models",
                path.parent,
                path,
            ):
                info = component.lstat()
                if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 1024:
                    raise PluginInstallError("Umgeleiteter Modellpfad.")
            if not stat.S_ISREG(info.st_mode):
                raise PluginInstallError("Keine regulaere Modelldatei.")
            path.unlink()
            return {"removed": True, "model_id": model_id}

    def _stage_interaktions_ki_tools(
        self, directory: Path, profile: str, model_id: str | None = None
    ) -> dict[str, Any]:
        """Create a metadata-only plan; ZIP downloads require explicit confirmation."""
        import subprocess

        if profile not in {"auto", "cpu", "cuda"}:
            raise PluginInstallError("Interaktions-KI-Profil muss auto, cpu oder cuda sein.")
        model_files = INTERAKTIONS_MODEL_FILES
        if not isinstance(model_id, str) or model_id not in model_files:
            raise PluginInstallError("Bitte vor der Installation ein Qwen3-Modell auswaehlen.")
        manifest_file = directory / "interaktions_ki_manifest.json"
        self._download_interaktions_ki_asset(
            "interaktions-ki-models-v2-manifest.json", manifest_file
        )
        try:
            tool_manifest = json.loads(manifest_file.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            raise PluginInstallError("Interaktions-KI-Release-Manifest ungueltig.") from exc
        if (
            tool_manifest.get("tool") != "interaktions-ki"
            or tool_manifest.get("status") != "release"
            or tool_manifest.get("installation") != "local-only-explicit-approval"
        ):
            raise PluginInstallError("Interaktions-KI-Release-Manifest nicht freigegeben.")
        has_cuda = False
        try:
            gpu = subprocess.run(
                ["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],
                capture_output=True,
                text=True,
                timeout=8,
                check=False,
            )
            has_cuda = gpu.returncode == 0 and bool(gpu.stdout.strip())
        except (OSError, subprocess.TimeoutExpired):
            pass
        if profile == "cuda" and not has_cuda:
            raise PluginInstallError("CUDA angefordert, aber keine NVIDIA-GPU verfuegbar.")
        selected = "cuda" if profile == "cuda" or (profile == "auto" and has_cuda) else "cpu"
        runtime = (tool_manifest.get("runtime") or {}).get("packages", {}).get(selected)
        models = tool_manifest.get("models")
        model = models.get(model_id) if isinstance(models, dict) else None
        if isinstance(model, dict) and model.get("gguf_file") != model_files[model_id]:
            raise PluginInstallError("Modell-ID und GGUF-Datei im Manifest widersprechen sich.")
        if not isinstance(runtime, dict) or not isinstance(model, dict):
            raise PluginInstallError("Runtime-/Modell-Eintrag im Release-Manifest fehlt.")
        pinned = {}
        for name, item in (("runtime", runtime), ("model", model)):
            filename = item.get("package")
            digest = str(item.get("sha256") or "").lower()
            if (
                not isinstance(filename, str)
                or not re.fullmatch(r"[A-Za-z0-9_.-]+\.zip", filename)
                or not re.fullmatch(r"[a-f0-9]{64}", digest)
            ):
                raise PluginInstallError("Ungueltiger Interaktions-KI-Paketeintrag.")
            pinned[name] = {
                "path": str(directory / ("interaktions_ki_" + name + ".zip")),
                "sha256": digest,
                "package": filename,
            }
            if item.get("multipart"):
                parts = item.get("parts")
                if not isinstance(parts, list) or not 1 <= len(parts) <= 16:
                    raise PluginInstallError("Ungueltige Modellarchiv-Teile.")
                checked = []
                for index, part in enumerate(parts, 1):
                    if (
                        not isinstance(part, dict)
                        or part.get("package") != filename + f".part{index:03d}"
                        or not re.fullmatch(r"[a-f0-9]{64}", str(part.get("sha256")))
                        or type(part.get("size")) is not int
                        or not 0 < part["size"] <= 1_900_000_000
                    ):
                        raise PluginInstallError("Ungueltiger Modellarchiv-Teil.")
                    checked.append(dict(part))
                if sum(x["size"] for x in checked) != item.get("size"):
                    raise PluginInstallError("Modellarchiv-Groesse stimmt nicht.")
                pinned[name]["parts"] = checked
            if "size" in item:
                if type(item["size"]) is not int or not 0 < item["size"] <= 12_000_000_000:
                    raise PluginInstallError("Ungueltige Archivgroesse.")
                pinned[name]["size"] = item["size"]
        return {
            "profile_requested": profile,
            "profile_selected": selected,
            "model_id": model_id,
            "packages": pinned,
        }

    def _download_interaktions_ki_package(self, item: dict[str, Any]) -> None:
        destination = Path(item["path"])
        try:
            if item.get("parts"):
                with destination.open("xb") as output:
                    for part in item["parts"]:
                        temporary = destination.parent / part["package"]
                        try:
                            self._download_interaktions_ki_asset(part["package"], temporary)
                            with temporary.open("rb") as stream:
                                if (
                                    temporary.stat().st_size != part["size"]
                                    or hashlib.file_digest(stream, "sha256").hexdigest()
                                    != part["sha256"]
                                ):
                                    raise PluginInstallError(
                                        "Interaktions-KI-Teil SHA256/Groesse falsch."
                                    )
                                stream.seek(0)
                                shutil.copyfileobj(stream, output)
                        finally:
                            temporary.unlink(missing_ok=True)
            else:
                self._download_interaktions_ki_asset(item["package"], destination)
            if "size" in item and destination.stat().st_size != item["size"]:
                raise PluginInstallError("Interaktions-KI-Download Groesse falsch.")
            with destination.open("rb") as handle:
                if hashlib.file_digest(handle, "sha256").hexdigest() != item["sha256"]:
                    raise PluginInstallError(
                        "Interaktions-KI-Download SHA256 falsch: " + item["package"]
                    )
        except Exception:
            destination.unlink(missing_ok=True)
            raise

    def create_install_plan(
        self,
        filename: str,
        body: bytes,
        sha256: str,
        replace: bool,
        speech_profile: str | None = None,
        interaktions_ki_profile: str = "auto",
        interaktions_ki_model: str | None = None,
    ) -> dict[str, Any]:
        expected = sha256.strip().lower()
        if not re.fullmatch(r"[0-9a-f]{64}", expected):
            raise PluginInstallError("Ungueltige SHA-256-Pruefsumme.")
        if hashlib.sha256(body).hexdigest() != expected:
            raise PluginInstallError("SHA-256-Pruefsumme stimmt nicht ueberein.")
        with self._install_plan_lock:
            self._cleanup_install_plans()
            plan_id = uuid.uuid4().hex
            directory = self._install_plan_dir / plan_id
            directory.mkdir(parents=True, exist_ok=False)
            package = directory / filename
            try:
                package.write_bytes(body)
                manifest = self.plugin_installer.inspect_package(package)
                plugin_id = str(manifest["id"])
                speech_profile = resolve_speech_install_profile(plugin_id, speech_profile)
                if (self.plugin_installer.plugin_root / plugin_id).exists() and not replace:
                    raise PluginInstallError(
                        "Plugin ist bereits installiert; Ersetzen muss bestaetigt werden."
                    )
                voice_plan = None
                if plugin_id == "mediahub.voice_assistant":
                    from windows_compute_node.runtime_support import (
                        voice_release_registration as voice_release,
                    )

                    try:
                        voice_release.validate_manifest(manifest)
                        voice_release.validate_archive(package)
                    except (OSError, ValueError, RuntimeError) as exc:
                        raise PluginInstallError("Voice-Paket: " + str(exc)) from exc
                    voice_plan = voice_release.plan_runtime(
                        self.runtime_dir, cuda=speech_profile == "cuda"
                    )
                    voice_plan.update(
                        {
                            "restart_required": True,
                            "restart_available": self.voice_restart_available,
                            "confirmation_header": "X-Voice-License-Ack",
                            "confirmation_value": "voice_model_terms_noncommercial_accepted",
                            "status_endpoint": "/plugins/voice/restart-status",
                        }
                    )
                runtime = manifest.get("runtime") or {}
                if not isinstance(runtime, dict):
                    raise PluginInstallError("Ungueltige Runtime-Deklaration.")
                python_packages = runtime.get("dependencies", [])
                if not isinstance(python_packages, list) or any(
                    not isinstance(x, str) for x in python_packages
                ):
                    raise PluginInstallError("Ungueltige Python-Abhaengigkeiten.")
                if speech_profile not in {"cpu", "cuda"}:
                    raise PluginInstallError("Ungueltiges Speech-Installationsprofil.")
                if speech_profile != "cpu" and plugin_id not in {
                    "mediahub.speech_to_text",
                    "mediahub.voice_assistant",
                }:
                    raise PluginInstallError(
                        "CUDA-Profil ist nur fuer Speech-to-Text oder Voice zulaessig."
                    )
                speech_runtime_asset = None
                if plugin_id == "mediahub.speech_to_text":
                    from windows_compute_node.runtime_support import speech_release_assets

                    profile_key = "gpu" if speech_profile == "cuda" else "cpu"
                    speech_runtime_asset = speech_release_assets.PINS["wheels"][profile_key][
                        "asset"
                    ]
                cuda_packages = []
                if manifest.get("id") == "mediahub.speech_to_text" and speech_profile == "cuda":
                    cuda_packages = runtime.get("cuda_dependencies", [])
                    expected_cuda = [
                        "nvidia-cublas-cu12==12.6.4.1",
                        "nvidia-cudnn-cu12==9.10.2.21",
                        "nvidia-cuda-runtime-cu12==12.6.77",
                    ]
                    if cuda_packages != expected_cuda:
                        raise PluginInstallError(
                            "Speech-CUDA-Abhaengigkeiten fehlen oder weichen "
                            "von den freigegebenen Versionen ab."
                        )
                dependencies = manifest.get("dependencies", [])
                if not isinstance(dependencies, list):
                    raise PluginInstallError("Ungueltige Plugin-Abhaengigkeiten.")
                # Resolve the entire dependency chain before the single approval.
                # Prefer local packages, otherwise obtain verified official release assets.
                catalog = self.runtime_dir / "plugin_package_catalog"
                provider = ReleaseDependencies(directory / "dependencies")
                steps = resolve(
                    self.plugin_installer, package, catalog, fetch_missing=provider.fetch
                )
                # Snapshot the exact bytes and hashes of every dependency.
                # Confirmation must not trust mutable catalog files.
                staged_steps = []
                for index, step in enumerate(steps):
                    source = Path(step["package_path"])
                    staged = directory / f"step_{index}.mhaiplugin"
                    if source != package:
                        shutil.copyfile(source, staged)
                    else:
                        staged = package
                    if hashlib.sha256(staged.read_bytes()).hexdigest() != step["sha256"]:
                        raise PluginInstallError(
                            "Abhaengigkeitspaket hat sich waehrend der Planung geaendert."
                        )
                    staged_steps.append({**step, "package_path": str(staged)})
                from windows_compute_node.plugins.dependency_plan import (
                    dependencies as get_plugin_dependencies,
                )
                from windows_compute_node.runtime_support import python_runtime

                needs_managed_python = any(
                    dep_id == "mediahub.python_runtime"
                    for step in staged_steps
                    for dep_id, _ in get_plugin_dependencies(
                        self.plugin_installer.inspect_package(Path(step["package_path"]))
                    )
                )
                if needs_managed_python:
                    needs_managed_python = not python_runtime.inspect_managed_python().get(
                        "ready", False
                    )
                ki_tools = (
                    self._stage_interaktions_ki_tools(
                        directory, interaktions_ki_profile, interaktions_ki_model
                    )
                    if plugin_id == "mediahub.interaktions_ki"
                    or (
                        plugin_id == "mediahub.voice_assistant"
                        and any(
                            step["plugin_id"] == "mediahub.interaktions_ki" for step in staged_steps
                        )
                    )
                    else None
                )
                response = {
                    "status": "plan_created",
                    "plan_id": plan_id,
                    "package": {
                        "plugin_id": plugin_id,
                        "name": str(manifest.get("name") or plugin_id),
                        "version": str(manifest.get("version") or ""),
                        "sha256": expected,
                    },
                    "plan": {
                        "replace": replace,
                        "python_packages": python_packages,
                        "speech_install_profile": (
                            speech_profile if plugin_id == "mediahub.speech_to_text" else None
                        ),
                        "speech_cuda_packages": cuda_packages,
                        "speech_runtime_asset": speech_runtime_asset,
                        "plugin_dependencies": [
                            x
                            for x in dependencies
                            if isinstance(x, dict)
                            and (not x.get("targets") or "windows_compute" in x.get("targets", []))
                        ],
                        "runtime_isolated": runtime.get("isolated") is True,
                        "installation_steps": [
                            {key: value for key, value in step.items() if key != "package_path"}
                            for step in staged_steps
                        ],
                        "managed_python_download": (
                            "MediaHub_Tools CPython 3.12.10 x64 (HTTPS, verified SHA256)"
                            if needs_managed_python
                            else None
                        ),
                        "confirmation_count": 1,
                        "voice_runtime": voice_plan,
                        "interaktions_ki_tools": (
                            {
                                "profile_requested": ki_tools["profile_requested"],
                                "profile_selected": ki_tools["profile_selected"],
                                "model_id": ki_tools["model_id"],
                                "packages": {
                                    k: {key: value for key, value in v.items() if key != "path"}
                                    for k, v in ki_tools["packages"].items()
                                },
                            }
                            if ki_tools
                            else None
                        ),
                        "interaktions_ki_approval": (
                            "Runtime und Modell werden erst nach Planbestaetigung installiert; "
                            "lokales Tool-Manifest und CPU/CUDA-Profil muessen "
                            "separat geprueft werden."
                            if plugin_id == "mediahub.interaktions_ki"
                            else None
                        ),
                    },
                }
                self._install_plans[plan_id] = {
                    "directory": directory,
                    "package": package,
                    "sha256": expected,
                    "voice_requested": plugin_id == "mediahub.voice_assistant",
                    "replace": replace,
                    "steps": staged_steps,
                    "needs_managed_python": needs_managed_python,
                    "interaktions_ki_tools": ki_tools,
                    "interaktions_ki_plugin_id": ("mediahub.interaktions_ki" if ki_tools else None),
                    "speech_profile": (
                        speech_profile
                        if plugin_id in {"mediahub.speech_to_text", "mediahub.voice_assistant"}
                        else "cpu"
                    ),
                    "expires": time.monotonic() + 900,
                }
                return response
            except Exception:
                self._remove_install_plan_directory(directory)
                raise

    def cancel_install_plan(self, plan_id: str) -> dict[str, Any]:
        with self._install_plan_lock:
            entry = self._install_plans.pop(plan_id, None)
            if entry:
                self._remove_install_plan_directory(entry["directory"])
        return {"cancelled": True}

    @plugin_maintenance
    def confirm_install_plan(
        self, plan_id: str, sha256: str, *, voice_license_ack=None
    ) -> dict[str, Any]:
        with self._install_plan_lock:
            self._cleanup_install_plans()
            entry = self._install_plans.get(plan_id)
            if entry is None:
                raise PluginInstallError("Installationsplan nicht vorhanden oder abgelaufen.")
            if sha256.strip().lower() != entry["sha256"]:
                raise PluginInstallError("SHA-256 stimmt nicht mit dem Installationsplan ueberein.")
            self._install_plans.pop(plan_id)
            try:
                if entry.get("voice_requested"):
                    if not self.voice_restart_available:
                        raise PluginInstallError(
                            "Regulaerer Voice-Neustart nur im Windows-Launcher verfuegbar."
                        )
                    try:
                        voice_release_restart.check_install(
                            self.runtime_dir,
                            cuda=entry["speech_profile"] == "cuda",
                            license_ack=voice_license_ack,
                        )
                    except (OSError, ValueError, RuntimeError) as exc:
                        raise PluginInstallError("Voice-Runtime: " + str(exc)) from exc
                ki_tools = entry.get("interaktions_ki_tools")
                if ki_tools:
                    # Only after approval: download both archives from the pinned release.
                    for item in ki_tools["packages"].values():
                        self._download_interaktions_ki_package(item)
                results = []
                for step in entry["steps"]:
                    package = Path(step["package_path"])
                    if hashlib.sha256(package.read_bytes()).hexdigest() != step["sha256"]:
                        raise PluginInstallError("Installationspaket nach Freigabe veraendert.")
                    from windows_compute_node.plugins.dependency_plan import (
                        dependencies as get_plugin_dependencies,
                    )

                    manifest = self.plugin_installer.inspect_package(package)
                    if any(
                        key == "mediahub.python_runtime"
                        for key, _ in get_plugin_dependencies(manifest)
                    ):
                        self._ensure_managed_python_after_approval()
                    if (
                        entry.get("voice_requested")
                        and step["plugin_id"] == "mediahub.voice_assistant"
                    ):
                        try:
                            request = voice_release_restart.stage_install(
                                self.runtime_dir,
                                package,
                                step["sha256"],
                                plan_id,
                                cuda=entry["speech_profile"] == "cuda",
                                license_ack=voice_license_ack,
                            )
                        except (OSError, ValueError, RuntimeError) as exc:
                            raise PluginInstallError("Voice-Neustart: " + str(exc)) from exc
                        return {
                            "installed": False,
                            "status": "restart_pending",
                            "restart_required": True,
                            "voice_restart": request,
                            "installation_steps": results,
                            "plugins": self.plugin_load_results,
                        }
                    result = self.install_plugin_package(
                        package,
                        expected_sha256=step["sha256"],
                        replace=step["replace"],
                        speech_profile=(
                            entry["speech_profile"]
                            if step["plugin_id"] == "mediahub.speech_to_text"
                            else "cpu"
                        ),
                        interaktions_ki_approved=(
                            entry["interaktions_ki_plugin_id"] == "mediahub.interaktions_ki"
                            and step["plugin_id"] == "mediahub.interaktions_ki"
                        ),
                        interaktions_ki_tools=(
                            ki_tools if step["plugin_id"] == "mediahub.interaktions_ki" else None
                        ),
                        **(
                            {"voice_approved": True}
                            if entry.get("voice_requested")
                            and step["plugin_id"] == "mediahub.voice_assistant"
                            else {}
                        ),
                    )
                    results.append(result)
                    if step["plugin_id"] == "mediahub.python_runtime":
                        self._ensure_managed_python_after_approval()
                return {
                    "installed": True,
                    "installation_steps": results,
                    "plugins": self.plugin_load_results,
                }
            finally:
                self._remove_install_plan_directory(entry["directory"])

    def _ensure_managed_python_after_approval(self) -> None:
        """Provision managed Python only after the single plan confirmation."""
        from windows_compute_node.runtime_support import python_runtime

        if python_runtime.inspect_managed_python().get("ready", False):
            return
        import importlib.util

        plugin = self.plugin_installer.plugin_root / "mediahub.python_runtime" / "plugin.py"
        if not plugin.is_file():
            raise PluginInstallError("Python-Runtime-Plugin nicht installiert.")
        spec = importlib.util.spec_from_file_location("mediahub_managed_python_install", plugin)
        if spec is None or spec.loader is None:
            raise PluginInstallError("Python-Runtime-Installer nicht ladbar.")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        result = module.install_from_tools_repo(confirmed=True)
        if not result.get("ready"):
            raise PluginInstallError("Python Runtime wurde nicht betriebsbereit installiert.")
        if not python_runtime.inspect_managed_python().get("ready", False):
            raise PluginInstallError(
                "Verwaltete Python 3.12.10 Runtime nach Installation nicht bereit."
            )

    @plugin_maintenance
    def install_plugin_package(
        self,
        package_path: Path,
        *,
        expected_sha256: str,
        replace: bool = False,
        speech_profile: str = "cpu",
        interaktions_ki_approved: bool = False,
        interaktions_ki_tools: dict[str, Any] | None = None,
        voice_approved: bool = False,
    ) -> dict[str, Any]:
        package_path = Path(package_path)

        expected = str(expected_sha256).strip().lower()

        if not expected:
            raise PluginInstallError("SHA-256-Prüfsumme fehlt.")

        digest = hashlib.sha256(package_path.read_bytes()).hexdigest()

        if digest != expected:
            raise PluginInstallError("SHA-256-Prüfsumme stimmt nicht mit dem Paket überein.")

        result = self.plugin_installer.install(
            package_path,
            replace=replace,
            speech_profile=speech_profile,
            interaktions_ki_approved=interaktions_ki_approved,
            interaktions_ki_tools=interaktions_ki_tools,
            **({"voice_approved": True} if voice_approved is True else {}),
        )

        loaded = self.reload_plugins()

        plugin_id = str(result.get("plugin_id") or result.get("id") or "")

        model_activation = None
        if (
            plugin_id == "mediahub.interaktions_ki"
            and (self.runtime_dir / "plugin_runtimes/interaktions_ki/pending_model.json").is_file()
        ):
            worker = self.workers.find_for_job("chat", worker_id="mediahub.interaktions_ki.worker")
            if not worker or worker.get("worker_id") != "mediahub.interaktions_ki.worker":
                raise PluginInstallError(
                    "Interaktions-KI-Worker fuer Modellwechsel nicht verfuegbar."
                )
            activate = getattr(worker["handler"], "activate_model_under_maintenance", None)
            if not callable(activate):
                raise PluginInstallError("Modellwechsel-Schnittstelle fehlt.")
            try:
                model_activation = activate()
            except Exception as exc:
                raise PluginInstallError(f"Modellwechsel fehlgeschlagen: {exc}") from exc

        runtime_result = next(
            (
                item
                for item in loaded
                if isinstance(item, dict)
                and str(item.get("plugin_id") or item.get("id") or "") == plugin_id
            ),
            None,
        )

        return {
            "installed": True,
            "plugin": result,
            "runtime": runtime_result,
            **({"model_activation": model_activation} if model_activation is not None else {}),
            "plugins": loaded,
            "workers": self.workers.list_workers(),
        }

    def health(self) -> dict[str, Any]:
        return {
            "status": "ok",
            "service": "mediahub-compute-node",
            "node_id": self.identity["node_id"],
        }

    def identity_info(
        self,
    ) -> dict[str, Any]:
        return {
            "node_id": self.identity["node_id"],
            "node_name": self.settings["node_name"],
            "node_type": "windows_compute",
        }

    def capabilities_info(
        self,
    ) -> dict[str, Any]:
        return get_capabilities()


class RequestHandler(
    BaseHTTPRequestHandler,
):
    api: ComputeNodeAPI

    def _send_json(
        self,
        status: int,
        payload: dict[str, Any],
    ) -> None:
        body = json.dumps(
            payload,
            ensure_ascii=False,
            indent=2,
        ).encode("utf-8")

        self.send_response(status)
        self.send_header(
            "Content-Type",
            "application/json; charset=utf-8",
        )
        self.send_header(
            "Content-Length",
            str(len(body)),
        )
        self.end_headers()
        self.wfile.write(body)

    def _send_voice_restart_response(self, result):
        request_id = result["voice_restart"]["id"]
        try:
            self._send_json(202, result)
            self.wfile.flush()
            voice_release_restart.arm_after_reply(self.api.runtime_dir, request_id)
        except (OSError, ValueError, RuntimeError):
            # Never grant a restart on a failed or unflushed response.
            voice_release_restart.fail(self.api.runtime_dir, request_id, "response_or_queue_failed")
            raise

    def _bearer_token(
        self,
    ) -> str | None:
        authorization = str(
            self.headers.get(
                "Authorization",
                "",
            )
        ).strip()

        prefix = "Bearer "

        if not authorization.startswith(prefix):
            return None

        return authorization[len(prefix) :].strip()

    def _authorized(self) -> bool:
        connection = self.api.settings.get("connection") or {}

        if not connection.get(
            "require_authentication",
            True,
        ):
            return True

        return self.api.token_store.validate(self._bearer_token())

    def _require_auth(self) -> bool:
        if self._authorized():
            self.api.runtime_status.mark_authenticated_request()
            return True

        self._send_json(
            401,
            {
                "error": "unauthorized",
                "detail": ("Gueltiges Compute-Node-API-Token erforderlich."),
            },
        )

        return False

    def _read_json(
        self,
    ) -> dict[str, Any]:
        try:
            length = int(
                self.headers.get(
                    "Content-Length",
                    "0",
                )
            )
        except ValueError:
            length = 0

        if length <= 0:
            return {}

        raw = self.rfile.read(length)

        try:
            data = json.loads(raw.decode("utf-8"))
        except (
            UnicodeDecodeError,
            json.JSONDecodeError,
        ):
            return {}

        if not isinstance(data, dict):
            return {}

        return data

    def _read_binary_body(
        self,
        *,
        max_bytes: int = 512 * 1024 * 1024,
    ) -> bytes:
        try:
            length = int(
                self.headers.get(
                    "Content-Length",
                    "0",
                )
            )
        except ValueError:
            length = 0

        if length <= 0:
            raise ValueError("Leerer Request-Body.")

        if length > max_bytes:
            raise ValueError("Plugin-Paket ist größer als 512 MiB.")

        body = self.rfile.read(length)

        if len(body) != length:
            raise ValueError("Plugin-Paket wurde nicht vollständig übertragen.")

        return body

    def do_POST(self) -> None:
        path = self.path.split(
            "?",
            1,
        )[0].rstrip("/")

        if path.startswith(voice_tool_api.PREFIX):
            voice_tool_api.handle_post(self, path)
            return

        if path == "/voice-settings":
            voice_settings_web.handle_save(self)
            return

        if path == "/voice-settings/network":
            voice_settings_web.handle_network(self)
            return

        if path == "/voice-settings/chat":
            voice_settings_web.handle_chat(self)
            return

        if path == "/voice-settings/control":
            voice_settings_web.handle_control(self)
            return

        if path == "/activity/heartbeat":
            if not self._require_auth():
                return

            try:
                self.api.activity.mediahub_heartbeat()
            except LifecycleUnavailable as exc:
                self._send_json(503, {"error": "node_busy", "detail": str(exc)})
                return

            self._send_json(
                200,
                {
                    "ok": True,
                    "activity": (self.api.activity.status()),
                },
            )
            return

        if path == "/plugins/uninstall":
            if not self._require_auth():
                return

            plugin_id = str(
                self.headers.get(
                    "X-Plugin-ID",
                    "",
                )
            ).strip()

            if not plugin_id:
                self._send_json(
                    400,
                    {"error": ("X-Plugin-ID fehlt.")},
                )
                return

            try:
                result = self.api.uninstall_plugin(plugin_id)
            except PluginInstallError as exc:
                self._send_json(
                    400,
                    {"error": str(exc)},
                )
                return
            except OSError as exc:
                self._send_json(
                    500,
                    {"error": str(exc)},
                )
                return

            if result.get("restart_required") is True:
                self._send_voice_restart_response(result)
            else:
                self._send_json(200, result)
            return

        if path.startswith("/plugins/plan/") and path.endswith("/confirm"):
            if not self._require_auth():
                return
            plan_id = path[len("/plugins/plan/") : -len("/confirm")].strip("/")
            if not re.fullmatch(r"[0-9a-f]{32}", plan_id):
                self._send_json(400, {"error": "invalid_plan_id"})
                return
            try:
                result = self.api.confirm_install_plan(
                    plan_id,
                    self.headers.get("X-Plugin-SHA256", ""),
                    **(
                        {"voice_license_ack": self.headers.get("X-Voice-License-Ack")}
                        if self.headers.get("X-Voice-License-Ack")
                        else {}
                    ),
                )
            except PluginInstallError as error:
                self._send_json(400, {"error": "plan_confirmation_failed", "detail": str(error)})
                return
            except OSError as error:
                self._send_json(500, {"error": "plugin_io_error", "detail": str(error)})
                return
            if result.get("restart_required") is True:
                self._send_voice_restart_response(result)
            else:
                self._send_json(201, result)
            return

        if path == "/plugins/install":
            if not self._require_auth():
                return
            self._send_json(
                409,
                {
                    "error": "install_plan_required",
                    "detail": (
                        "Direkte Installation deaktiviert. /plugins/plan und /confirm verwenden."
                    ),
                },
            )
            return

        if path == "/plugins/plan":
            if not self._require_auth():
                return

            filename = str(
                self.headers.get(
                    "X-Plugin-Filename",
                    "",
                )
            ).strip()

            expected_sha256 = str(
                self.headers.get(
                    "X-Plugin-SHA256",
                    "",
                )
            ).strip()

            replace_value = (
                str(
                    self.headers.get(
                        "X-Plugin-Replace",
                        "false",
                    )
                )
                .strip()
                .lower()
            )

            replace = replace_value in {
                "1",
                "true",
                "yes",
                "on",
            }

            safe_name = Path(filename).name

            if (
                not safe_name
                or safe_name != filename
                or not safe_name.lower().endswith(".mhaiplugin")
            ):
                self._send_json(
                    400,
                    {
                        "error": ("invalid_plugin_filename"),
                        "detail": ("Ungültiger .mhaiplugin-Dateiname."),
                    },
                )
                return

            if not expected_sha256:
                self._send_json(
                    400,
                    {
                        "error": ("missing_sha256"),
                        "detail": ("X-Plugin-SHA256 fehlt."),
                    },
                )
                return

            try:
                body = self._read_binary_body()
            except ValueError as error:
                self._send_json(
                    400,
                    {
                        "error": ("invalid_plugin_body"),
                        "detail": str(error),
                    },
                )
                return

            try:
                result = self.api.create_install_plan(
                    safe_name,
                    body,
                    expected_sha256,
                    replace,
                    self.headers.get("X-Speech-Install-Profile"),
                    str(self.headers.get("X-Interaktions-KI-Profile", "auto")).strip().lower(),
                    self.headers.get("X-Interaktions-KI-Model"),
                )

            except PluginInstallError as error:
                self._send_json(
                    400,
                    {
                        "error": ("plugin_install_failed"),
                        "detail": str(error),
                    },
                )
                return

            except OSError as error:
                self._send_json(
                    500,
                    {
                        "error": ("plugin_io_error"),
                        "detail": str(error),
                    },
                )
                return

            self._send_json(
                200,
                result,
            )
            return

        if path == "/plugins":
            if not self._require_auth():
                return

            self._send_json(
                200,
                {"plugins": (self.api.plugin_load_results)},
            )
            return

        if path == "/workers":
            if not self._require_auth():
                return

            self._send_json(
                200,
                {"workers": (self.api.workers.list_workers())},
            )
            return

        if path.startswith("/jobs/") and path.endswith("/input"):
            if not self._require_auth():
                return

            job_id = path[len("/jobs/") : -len("/input")].strip("/")

            if not job_id:
                self._send_json(
                    400,
                    {
                        "error": "invalid_job_id",
                    },
                )
                return

            job = self.api.jobs.get(job_id)

            if job is None:
                self._send_json(
                    404,
                    {
                        "error": "job_not_found",
                        "job_id": job_id,
                    },
                )
                return

            if job.get("status") != "queued":
                self._send_json(
                    409,
                    {
                        "error": "job_not_queued",
                        "job_id": job_id,
                    },
                )
                return

            filename = str(
                self.headers.get(
                    "X-Input-Filename",
                    "",
                )
            ).strip()

            safe_name = Path(filename).name

            if not safe_name or safe_name != filename:
                self._send_json(
                    400,
                    {
                        "error": "invalid_input_filename",
                    },
                )
                return

            try:
                content_length = int(
                    self.headers.get(
                        "Content-Length",
                        "0",
                    )
                )
            except ValueError:
                content_length = 0

            if content_length <= 0:
                self._send_json(
                    400,
                    {
                        "error": "empty_input",
                    },
                )
                return

            upload_dir = self.api.runtime_dir / "job_inputs" / job_id

            upload_dir.mkdir(
                parents=True,
                exist_ok=True,
            )

            target = upload_dir / safe_name

            temporary = target.with_suffix(target.suffix + ".part")

            if temporary.exists():
                temporary.unlink()

            remaining = content_length

            try:
                with temporary.open("wb") as handle:
                    while remaining > 0:
                        chunk = self.rfile.read(
                            min(
                                remaining,
                                1024 * 1024,
                            )
                        )

                        if not chunk:
                            raise ValueError("Eingabedatei wurde nicht vollständig übertragen.")

                        handle.write(chunk)
                        remaining -= len(chunk)

                temporary.replace(target)

                updated = self.api.jobs.update_payload(
                    job_id,
                    {
                        "input": str(target),
                        "input_info": {
                            "filename": safe_name,
                            "size": content_length,
                        },
                    },
                )

            except Exception as error:
                if temporary.exists():
                    temporary.unlink()

                if target.exists():
                    target.unlink()

                self._send_json(
                    400,
                    {
                        "error": "input_upload_failed",
                        "detail": str(error),
                    },
                )
                return

            self._send_json(
                200,
                {
                    "job": updated,
                    "input": (updated.get("payload", {}).get("input", {})),
                },
            )
            return

        if path.startswith("/jobs/") and path.endswith("/execute"):
            if not self._require_auth():
                return

            job_id = path[len("/jobs/") : -len("/execute")].strip("/")

            if not job_id:
                self._send_json(
                    400,
                    {
                        "error": "invalid_job_id",
                    },
                )
                return

            try:
                job = self.api.dispatcher.execute(job_id)
            except LifecycleUnavailable as exc:
                self._send_json(503, {"error": "node_busy", "detail": str(exc)})
                return
            except KeyError:
                self._send_json(
                    404,
                    {
                        "error": "job_not_found",
                        "job_id": job_id,
                    },
                )
                return

            self._send_json(
                200,
                job,
            )
            return

        if path == "/jobs":
            if not self._require_auth():
                return

            payload = self._read_json()

            job_type = str(payload.get("job_type") or "").strip()

            if not job_type:
                self._send_json(
                    400,
                    {
                        "error": "invalid_job",
                        "detail": ("job_type ist erforderlich."),
                    },
                )
                return

            job = self.api.jobs.create(
                job_type=job_type,
                payload=(
                    payload.get("payload")
                    if isinstance(
                        payload.get("payload"),
                        dict,
                    )
                    else {}
                ),
                execution=(
                    payload.get("execution")
                    if isinstance(
                        payload.get("execution"),
                        dict,
                    )
                    else {}
                ),
            )

            self._send_json(
                201,
                job,
            )
            return

        if path == "/pair":
            payload = self._read_json()

            code = str(payload.get("code") or "").strip()

            if not self.api.pairing.validate(code):
                self._send_json(
                    403,
                    {
                        "error": "pairing_failed",
                        "detail": ("Pairing-Code ist ungueltig oder abgelaufen."),
                    },
                )
                return

            self._send_json(
                200,
                {
                    "status": "paired",
                    "node_id": (self.api.identity["node_id"]),
                    "node_name": (self.api.settings["node_name"]),
                    "node_type": ("windows_compute"),
                    "api_token": (self.api.api_token),
                },
            )
            return

        self._send_json(
            404,
            {
                "error": "not_found",
                "path": path or "/",
            },
        )

    def do_DELETE(self) -> None:
        path = self.path.split(
            "?",
            1,
        )[0].rstrip("/")

        if path.startswith("/plugins/interaktions-ki/models/"):
            if not self._require_auth():
                return
            try:
                result = self.api.remove_interaktions_model(path.rsplit("/", 1)[-1])
            except (PluginInstallError, OSError) as exc:
                self._send_json(400, {"error": str(exc)})
                return
            self._send_json(200, result)
            return

        if path.startswith("/plugins/plan/"):
            if not self._require_auth():
                return
            plan_id = path[len("/plugins/plan/") :]
            if not re.fullmatch(r"[0-9a-f]{32}", plan_id):
                self._send_json(400, {"error": "invalid_plan_id"})
                return
            self._send_json(200, self.api.cancel_install_plan(plan_id))
            return

        if path.startswith("/jobs/"):
            if not self._require_auth():
                return

            job_id = path[len("/jobs/") :].strip()

            job = self.api.jobs.cancel(job_id)

            if job is not None:
                self.api.dispatcher._cleanup_input(job_id)

            if job is None:
                self._send_json(
                    404,
                    {
                        "error": "job_not_found",
                        "job_id": job_id,
                    },
                )
                return

            self._send_json(
                200,
                job,
            )
            return

        self._send_json(
            404,
            {
                "error": "not_found",
                "path": path or "/",
            },
        )

    def do_GET(self) -> None:
        path = self.path.split(
            "?",
            1,
        )[0].rstrip("/")

        if path == "/plugins/interaktions-ki/models":
            if not self._require_auth():
                return
            self._send_json(200, self.api.interaktions_ki_model_options())
            return

        if path == "/plugins/voice/restart-status":
            if not self._require_auth():
                return
            import os

            self._send_json(
                200,
                {
                    **voice_release_restart.status(self.api.runtime_dir),
                    "node_id": self.api.identity["node_id"],
                    "pid": os.getpid(),
                },
            )
            return

        if path.startswith(voice_tool_api.PREFIX):
            voice_tool_api.handle_get(self, path)
            return

        if path in ("/voice-settings", "/voice-settings/live"):
            voice_settings_web.handle_get(self, live=path.endswith("/live"))
            return

        if path == "/status":
            self._send_status_page()
            return

        if path == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
            return

        if path == "/health":
            self._send_json(
                200,
                self.api.health(),
            )
            return

        if path == "/pair/status":
            status = self.api.pairing.status()

            self._send_json(
                200,
                {
                    "pairing": status,
                    "node_id": (self.api.identity["node_id"]),
                },
            )
            return

        if path == "/plugins":
            if not self._require_auth():
                return

            self._send_json(
                200,
                {"plugins": (self.api.plugin_load_results)},
            )
            return

        if path == "/workers":
            if not self._require_auth():
                return

            self._send_json(
                200,
                {"workers": (self.api.workers.list_workers())},
            )
            return

        if path == "/jobs":
            if not self._require_auth():
                return

            self._send_json(
                200,
                {"jobs": (self.api.jobs.list_jobs())},
            )
            return

        if path.startswith("/jobs/"):
            if not self._require_auth():
                return

            job_id = path[len("/jobs/") :].strip()

            job = self.api.jobs.get(job_id)

            if job is None:
                self._send_json(
                    404,
                    {
                        "error": "job_not_found",
                        "job_id": job_id,
                    },
                )
                return

            self._send_json(
                200,
                job,
            )
            return

        if path == "/identity":
            if not self._require_auth():
                return

            self._send_json(
                200,
                self.api.identity_info(),
            )
            return

        if path == "/capabilities":
            if not self._require_auth():
                return

            self._send_json(
                200,
                self.api.capabilities_info(),
            )
            return

        self._send_json(
            404,
            {
                "error": "not_found",
                "path": path or "/",
            },
        )

    def _send_status_page(self) -> None:
        """Serve the local browser status page."""
        client_ip = str(self.client_address[0])

        if client_ip not in {"127.0.0.1", "::1"}:
            self._send_json(
                403,
                {
                    "error": "local_status_only",
                    "detail": "Die Statusseite ist nur lokal verfügbar.",
                },
            )
            return

        info = self.api.capabilities_info()
        identity = self.api.identity_info()

        plugin_results = list(getattr(self.api, "plugin_load_results", []) or [])
        plugin_rows = []

        for plugin in plugin_results:
            name = str(plugin.get("name") or plugin.get("plugin_id") or "Unbekannt")
            version = str(plugin.get("version") or "-")
            loaded = plugin.get("loaded")
            error = str(plugin.get("error") or plugin.get("detail") or "").strip()
            workers = plugin.get("workers") or []

            state_class = "starting"
            state_text = "Wird geprüft"

            if loaded is True:
                state_class = "ready"
                state_text = "Bereit"

            if error:
                state_class = "error"
                state_text = "Fehler"

            worker_text = ", ".join(str(item) for item in workers) or "Keine"

            error_html = ""

            if error:
                error_html = '<div class="plugin-error">' + html_lib.escape(error) + "</div>"

            plugin_rows.append(
                '<div class="plugin-row">'
                f'<span class="plugin-dot {state_class}"></span>'
                '<div class="plugin-info">'
                f"<strong>{html_lib.escape(name)}</strong>"
                f"<span>v{html_lib.escape(version)} · {state_text}</span>"
                f"<small>Worker: {html_lib.escape(worker_text)}</small>"
                f"{error_html}"
                "</div>"
                "</div>"
            )

        web_status = self.api.interaktions_ki_web.status()
        web_rows = []
        for label, key, error_key in (
            ("Lokaler Chat (127.0.0.1:8768)", "http", "http_error"),
            ("HTTPS im Heimnetz (8769)", "https", "https_error"),
        ):
            state = str(web_status[key])
            error = str(web_status.get(error_key) or "")
            web_rows.append(
                '<div class="plugin-row"><div class="plugin-info">'
                f"<strong>{html_lib.escape(label)}</strong>"
                f"<span>{html_lib.escape(state)}</span>"
                + (f'<div class="plugin-error">{html_lib.escape(error)}</div>' if error else "")
                + "</div></div>"
            )
        if web_status.get("error") and not any(
            web_status.get(k) for k in ("http_error", "https_error")
        ):
            web_rows.append(
                '<div class="plugin-error">' + html_lib.escape(str(web_status["error"])) + "</div>"
            )
        web_status_html = "".join(web_rows)

        plugins_html = "".join(plugin_rows)

        if not plugins_html:
            plugins_html = '<div class="plugin-empty">Keine Plugins installiert oder geladen.</div>'

        accelerators = info.get("accelerators") or []
        gpu_names = (
            ", ".join(
                str(item.get("name", "")).strip()
                for item in accelerators
                if str(item.get("name", "")).strip()
            )
            or "Keine GPU erkannt"
        )

        platform_name = str(info.get("platform") or "Windows")
        machine = str(info.get("machine") or "AMD64")
        node_id = str(identity.get("node_id") or "Unbekannt")

        activity_status = self.api.activity.status()

        node_state = str(activity_status.get("state") or "ready")

        node_state_class = "ready"
        node_state_text = "Aktiv"
        node_state_detail = "Compute Node ist betriebsbereit"

        if node_state == "sleeping":
            node_state_class = "offline"
            node_state_text = "Ruhemodus"
            node_state_detail = "Plugins befinden sich im Ruhemodus"

        if node_state == "waking":
            node_state_class = "starting"
            node_state_text = "Wird aktiviert"
            node_state_detail = "Plugins werden aufgeweckt"

        if node_state == "error":
            node_state_class = "error"
            node_state_text = "Fehler"
            node_state_detail = str(activity_status.get("last_error") or "Lifecycle-Fehler")

        mediahub_connected = bool(activity_status.get("mediahub_connected"))

        mediahub_state_class = "offline"
        mediahub_state_text = "Nicht verbunden"

        if mediahub_connected:
            mediahub_state_class = "ready"
            mediahub_state_text = "Verbunden"

        active_jobs = int(activity_status.get("active_jobs") or 0)

        idle_seconds = activity_status.get("idle_seconds")
        idle_timeout = float(activity_status.get("idle_timeout_seconds") or 0.0)

        last_seen_text = "Noch kein Heartbeat"

        if idle_seconds is not None:
            last_seen_text = f"Vor {int(idle_seconds)} Sekunden"

        sleep_text = "Wartet auf MediaHub"

        if idle_seconds is not None:
            remaining = max(
                0,
                int(idle_timeout - float(idle_seconds)),
            )
            remaining_minutes = remaining // 60
            remaining_seconds = remaining % 60
            sleep_text = f"{remaining_minutes:02d}:{remaining_seconds:02d} Minuten"

        if node_state == "sleeping":
            sleep_text = "Aktiv"

        voice_settings_link = voice_settings_web.status_link(self)
        html = f"""<!doctype html>
<html lang="de">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>MediaHub Compute Node</title>
<style>
:root {{
    color-scheme: dark;
    font-family: "Segoe UI", system-ui, sans-serif;
}}
* {{
    box-sizing: border-box;
}}
body {{
    margin: 0;
    min-height: 100vh;
    background: #0d1117;
    color: #f4f7fb;
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 32px;
}}
.panel {{
    width: min(820px, 100%);
    background: #11151d;
    border: 1px solid #202938;
    border-radius: 18px;
    padding: 30px;
    box-shadow: 0 22px 70px rgba(0, 0, 0, .38);
}}
.header {{
    display: flex;
    gap: 18px;
    align-items: center;
}}
.logo {{
    width: 62px;
    height: 62px;
    border-radius: 16px;
    display: grid;
    place-items: center;
    font-size: 34px;
    font-weight: 800;
    color: #48c7ff;
    background: #17202c;
    box-shadow: 0 0 26px rgba(72, 199, 255, .18);
}}
h1 {{
    margin: 0;
    font-size: 27px;
}}
.version {{
    margin-top: 5px;
    color: #8e9aaa;
}}
.status {{
    margin-top: 28px;
    background: #19212c;
    border-radius: 14px;
    padding: 18px 20px;
    display: flex;
    align-items: center;
    gap: 12px;
}}
.dot {{
    width: 12px;
    height: 12px;
    border-radius: 50%;
    background: #43d17b;
    box-shadow: 0 0 16px rgba(67, 209, 123, .6);
}}
.status strong {{
    font-size: 18px;
}}
.details {{
    margin-top: 18px;
    background: #151b24;
    border-radius: 14px;
    overflow: hidden;
}}
.row {{
    display: grid;
    grid-template-columns: 150px 1fr;
    gap: 24px;
    padding: 15px 20px;
    border-bottom: 1px solid #212a36;
}}
.row:last-child {{
    border-bottom: 0;
}}
.label {{
    color: #7f8b99;
}}
.value {{
    font-weight: 600;
    overflow-wrap: anywhere;
}}
.plugin-status-section {{
    margin-top: 22px;
    background: #151b24;
    border-radius: 14px;
    overflow: hidden;
}}

.plugin-status-title {{
    padding: 16px 20px;
    font-size: 18px;
    font-weight: 700;
    border-bottom: 1px solid #212a36;
}}

.plugin-row {{
    display: flex;
    gap: 14px;
    align-items: flex-start;
    padding: 15px 20px;
    border-bottom: 1px solid #212a36;
}}

.plugin-row:last-child {{
    border-bottom: 0;
}}

.plugin-dot {{
    width: 12px;
    height: 12px;
    border-radius: 50%;
    margin-top: 5px;
    flex: 0 0 auto;
}}

.plugin-dot.ready {{
    background: #43d17b;
    box-shadow: 0 0 14px rgba(67, 209, 123, 0.6);
}}

.plugin-dot.starting {{
    background: #e8bd45;
    box-shadow: 0 0 14px rgba(232, 189, 69, 0.5);
}}

.plugin-dot.offline {{
    background: #697687;
    box-shadow: 0 0 10px rgba(105, 118, 135, 0.35);
}}

.plugin-dot.error {{
    background: #ef5b5b;
    box-shadow: 0 0 14px rgba(239, 91, 91, 0.55);
}}

.plugin-info {{
    display: flex;
    flex-direction: column;
    gap: 3px;
}}

.plugin-info span,
.plugin-info small {{
    color: #8e9aaa;
}}

.plugin-error {{
    color: #ff8080;
    margin-top: 4px;
    overflow-wrap: anywhere;
}}

.plugin-empty {{
    padding: 18px 20px;
    color: #8e9aaa;
}}
.footer {{
    margin-top: 20px;
    color: #697687;
    font-size: 13px;
}}
</style>
</head>
<body>
<main class="panel">
    <div class="header">
        <div class="logo">M</div>
        <div>
            <h1>MediaHub Compute Node</h1>
            <div class="version">Version {WINDOWS_COMPUTE_NODE_VERSION}</div>
        </div>
    </div>

    <div class="status">
        <span class="plugin-dot {node_state_class}"></span>
        <strong>{node_state_text}</strong>
        <span>{html_lib.escape(node_state_detail)}</span>
    </div>

    <div class="details">
        <div class="row">
            <div class="label">MediaHub</div>
            <div class="value">
                <span class="plugin-dot {mediahub_state_class}"></span>
                {mediahub_state_text}
            </div>
        </div>
        <div class="row">
            <div class="label">Letzte Aktivität</div>
            <div class="value">{last_seen_text}</div>
        </div>
        <div class="row">
            <div class="label">Aktive Jobs</div>
            <div class="value">{active_jobs}</div>
        </div>
        <div class="row">
            <div class="label">Ruhemodus</div>
            <div class="value">{sleep_text}</div>
        </div>
        <div class="row">
            <div class="label">Node-ID</div>
            <div class="value">{node_id}</div>
        </div>
        <div class="row">
            <div class="label">Port</div>
            <div class="value">8766</div>
        </div>
        <div class="row">
            <div class="label">Plattform</div>
            <div class="value">{platform_name} ({machine})</div>
        </div>
        <div class="row">
            <div class="label">Hardware</div>
            <div class="value">{gpu_names}</div>
        </div>
    </div>

    <section class="plugin-status-section">
        <div class="plugin-status-title">
            Installierte Plugins
        </div>
        {plugins_html}
    </section>
    <section class="plugin-status-section">
        <div class="plugin-status-title">Interaktions-KI Webserver</div>
        {web_status_html}
    </section>
    {voice_settings_link}
    <div class="footer">
        Lokale Statusseite · API-Token wird nicht angezeigt.
    </div>
</main>
</body>
</html>
"""

        payload = html.encode("utf-8")

        self.send_response(200)
        self.send_header(
            "Content-Type",
            "text/html; charset=utf-8",
        )
        self.send_header(
            "Content-Length",
            str(len(payload)),
        )
        self.send_header(
            "Cache-Control",
            "no-store",
        )
        self.end_headers()
        self.wfile.write(payload)

    def log_message(
        self,
        format: str,
        *args: object,
    ) -> None:
        print(
            "[HTTP]",
            self.address_string(),
            "-",
            format % args,
        )


def create_server(
    runtime_dir: Path,
    host: str,
    port: int,
) -> tuple[ThreadingHTTPServer, ComputeNodeAPI]:
    """Create the Compute Node API without starting its serve loop."""
    api = ComputeNodeAPI(runtime_dir)

    RequestHandler.api = api

    server = ThreadingHTTPServer(
        (host, port),
        RequestHandler,
    )

    return server, api


def run_server(
    runtime_dir: Path,
    host: str,
    port: int,
) -> None:
    server, api = create_server(
        runtime_dir=runtime_dir,
        host=host,
        port=port,
    )

    print(f"Compute-Node API aktiv: http://{host}:{port}")

    print(
        "Endpunkte: "
        "/health, /pair, /pair/status, "
        "/identity, /capabilities, "
        "/plugins, /workers, "
        "/jobs, /jobs/{id}, "
        "/jobs/{id}/execute"
    )

    print()
    print(
        "PAIRING-CODE:",
        api.pairing_code,
    )

    print(
        "Gueltig fuer:",
        api.pairing.lifetime_seconds,
        "Sekunden",
    )

    try:
        api.activity.start_watcher()
        api.interaktions_ki_web.start()
        server.serve_forever()
    except KeyboardInterrupt:
        print()
        print("Compute-Node API wird beendet.")
    finally:
        try:
            errors = api.shutdown_plugins()
            if errors:
                print("Plugin shutdown errors:", errors)
        finally:
            server.server_close()
