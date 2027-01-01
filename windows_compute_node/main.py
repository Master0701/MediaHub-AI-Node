"""Windows entry point for the MediaHub Compute Node."""

from __future__ import annotations

import logging
import os
import sys
import threading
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
from windows_compute_node.runtime_support import voice_release_restart
from windows_compute_node.runtime_support import voice_restart_maintenance as voice_restart
from windows_compute_node.runtime_support.download_tls import configure_download_tls
from windows_compute_node.service.api_server import (
    create_server,
)
from windows_compute_node.service.lan_address import resolve_lan_host
from windows_compute_node.service.node_logging import open_log_handler
from windows_compute_node.tray.tray_app import (
    ComputeNodeTray,
    restart_current_process,
)
from windows_compute_node.version import (
    WINDOWS_COMPUTE_NODE_VERSION,
)


def _runtime_dir() -> Path:
    """Return the persistent Windows Compute Node runtime directory."""
    if not getattr(sys, "frozen", False):
        return Path(__file__).resolve().parent / "runtime"

    executable_dir = Path(sys.executable).resolve().parent

    installed_marker = executable_dir / "installed.mode"

    if installed_marker.is_file():
        program_data = os.environ.get(
            "PROGRAMDATA",
            "",
        ).strip()

        if program_data:
            return Path(program_data) / "MediaHub" / "ComputeNode"

    return executable_dir / "runtime"


def _resource_path(
    relative_path: str,
) -> Path:
    """Return a source or PyInstaller bundled resource path."""
    bundle_root = getattr(
        sys,
        "_MEIPASS",
        None,
    )

    if bundle_root:
        return Path(bundle_root) / relative_path

    return Path(__file__).resolve().parent / relative_path


def _status_text(
    identity: dict[str, Any],
    settings: dict[str, Any],
) -> str:
    return (
        "MediaHub Compute Node läuft\n\n"
        f"Version: {WINDOWS_COMPUTE_NODE_VERSION}\n"
        f"Node-ID: {identity['node_id']}\n"
        f"Name: {settings['node_name']}\n"
        f"Port: {settings['listen_port']}"
    )


def _info_text(
    identity: dict[str, Any],
    settings: dict[str, Any],
    capabilities: dict[str, Any],
) -> str:
    cpu = capabilities["cpu"]

    accelerator_names = []

    for device in capabilities["accelerators"]:
        name = str(device.get("name") or "Unbekannt")

        accelerator_names.append(name)

    accelerators = ", ".join(accelerator_names) if accelerator_names else "Keine"

    return (
        "MediaHub Compute Node\n\n"
        f"Version: {WINDOWS_COMPUTE_NODE_VERSION}\n"
        f"Node-ID: {identity['node_id']}\n"
        f"Name: {settings['node_name']}\n"
        f"Platform: {capabilities['platform']} "
        f"{capabilities['machine']}\n"
        f"CPU: {cpu['name']}\n"
        f"Beschleuniger: {accelerators}\n"
        f"API-Port: {settings['listen_port']}"
    )


def _configure_logging(runtime: Path) -> Path:
    """Configure persistent Compute Node logging."""
    file_handler, log_path = open_log_handler(runtime)

    root_logger = logging.getLogger()
    root_logger.setLevel(logging.INFO)

    for handler in list(root_logger.handlers):
        root_logger.removeHandler(handler)

    formatter = logging.Formatter("%(asctime)s | %(levelname)s | %(name)s | %(message)s")

    file_handler.setFormatter(formatter)
    root_logger.addHandler(file_handler)

    # Beim normalen Quellstart bleibt die Konsole zusätzlich hilfreich.
    # Eine windowed PyInstaller-EXE besitzt dagegen kein stdout/stderr.
    if not getattr(sys, "frozen", False) and sys.stderr is not None:
        console_handler = logging.StreamHandler(sys.stderr)
        console_handler.setFormatter(formatter)
        root_logger.addHandler(console_handler)

    return log_path


def _on_web_credentials_saved(api, settings, logger):
    try:
        host = resolve_lan_host(
            settings.get("lan_https", {}),
            os.environ.get("MEDIAHUB_INTERAKTIONS_KI_LAN_HOST", ""),
        )
        if host:
            os.environ["MEDIAHUB_INTERAKTIONS_KI_LAN_HOST"] = host
            api.interaktions_ki_web.start_lan()
    except ValueError as exc:
        logger.error("LAN HTTPS: %s", exc)


def main() -> int:
    runtime = _runtime_dir()
    runtime.mkdir(parents=True, exist_ok=True)
    with voice_restart.runtime_lease(runtime):
        return _run_node(runtime)


def _run_node(runtime: Path) -> int:

    os.environ["MEDIAHUB_COMPUTE_RUNTIME"] = str(runtime)

    log_path = _configure_logging(runtime)
    logger = logging.getLogger("windows_compute_node")

    logger.info(
        "MediaHub Compute Node v%s startet.",
        WINDOWS_COMPUTE_NODE_VERSION,
    )
    logger.info(
        "Runtime-Verzeichnis: %s",
        runtime,
    )
    logger.info(
        "Logdatei: %s",
        log_path,
    )

    # Configure the verified CA bundle before any runtime or plugin download.
    logger.info("HTTPS CA configuration: %s", configure_download_tls())

    # No API, registry or plugin worker has been constructed yet.
    result = voice_restart.apply_at_startup(runtime)
    if result is not None:
        logger.info("Private Voice maintenance completed before worker startup.")
    regular_result = voice_release_restart.apply_at_startup(runtime)
    if regular_result is not None:
        logger.info("Regular Voice maintenance: %s", regular_result.get("state"))

    identity = NodeIdentity(runtime / "node_identity.json").load_or_create()

    settings = NodeSettings(runtime / "settings.json").load()

    # Select LAN HTTPS IP before starting the web bridge and tray.
    from windows_compute_node.security.web_credentials import NodeWebCredentials

    credentials = NodeWebCredentials(runtime / "security" / "web_credentials.json")
    if credentials.configured():
        try:
            lan_host = resolve_lan_host(
                settings.get("lan_https", {}),
                os.environ.get("MEDIAHUB_INTERAKTIONS_KI_LAN_HOST", ""),
            )
            if lan_host:
                os.environ["MEDIAHUB_INTERAKTIONS_KI_LAN_HOST"] = lan_host
                logger.info("LAN HTTPS IP: %s", lan_host)
            else:
                os.environ.pop("MEDIAHUB_INTERAKTIONS_KI_LAN_HOST", None)
                logger.warning("LAN HTTPS: keine geeignete IPv4")
        except ValueError as exc:
            os.environ.pop("MEDIAHUB_INTERAKTIONS_KI_LAN_HOST", None)
            logger.error("LAN HTTPS: %s", exc)
    else:
        os.environ.pop("MEDIAHUB_INTERAKTIONS_KI_LAN_HOST", None)

    capabilities = get_capabilities()

    host = str(settings["listen_host"])

    port = int(settings["listen_port"])

    server, api = create_server(
        runtime_dir=runtime,
        host=host,
        port=port,
    )

    server_thread = threading.Thread(
        target=server.serve_forever,
        name="compute-node-api",
        daemon=True,
    )

    server_thread.start()
    api.activity.start_watcher()
    api.interaktions_ki_web.start()

    logger.info(
        "Compute-Node-API gestartet: %s:%s",
        host,
        port,
    )

    shutdown_lock = threading.Lock()
    shutting_down = False
    voice_restart_stop = threading.Event()

    def stop_node(*, voice_request_id=None, regular_voice_request_id=None) -> bool:
        nonlocal shutting_down

        with shutdown_lock:
            if shutting_down:
                return False

            shutting_down = True
            voice_restart_stop.set()

        if voice_request_id is not None or regular_voice_request_id is not None:
            # Refuse new connections first; drain the actual activity controller
            # and stop every plugin. Failure never grants a startup handoff.
            server.shutdown()
            try:
                errors = api.shutdown_plugins()
                if errors:
                    raise RuntimeError(f"Plugin shutdown failed: {errors}")
            finally:
                server.server_close()
            if regular_voice_request_id is not None:
                voice_release_restart.mark_handoff(runtime, regular_voice_request_id)
            else:
                voice_restart.mark_handoff(runtime, voice_request_id)
            return True

        logger.info("MediaHub Compute Node wird beendet.")

        try:
            errors = api.shutdown_plugins()
            if errors:
                logger.error("Plugin shutdown errors: %s", errors)
        finally:
            server.shutdown()
            server.server_close()

        logger.info("Compute-Node-API beendet.")
        return True

    def restart_node(*, voice_request_id=None, regular_voice_request_id=None) -> None:
        logger.info("Neustart wurde angefordert.")
        if not stop_node(
            voice_request_id=voice_request_id, regular_voice_request_id=regular_voice_request_id
        ):
            if voice_request_id is not None or regular_voice_request_id is not None:
                raise RuntimeError("Node shutdown already in progress")
            return
        if getattr(sys, "frozen", False):
            # A one-file PyInstaller restart must not reuse the dying bundle.
            os.environ["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
        restart_current_process()

    tray = ComputeNodeTray(
        icon_path=_resource_path("assets/MediaHub-Compute-Node.ico"),
        runtime_dir=runtime,
        log_path=log_path,
        version=WINDOWS_COMPUTE_NODE_VERSION,
        node_id_provider=lambda: str(api.identity["node_id"]),
        status_provider=lambda: _status_text(
            identity,
            settings,
        ),
        info_provider=lambda: capabilities,
        runtime_status_provider=lambda: api.runtime_status.snapshot(api.jobs.list_jobs()),
        pairing_code_provider=lambda: str(api.pairing_code or ""),
        pairing_status_provider=api.pairing.status,
        stop_callback=stop_node,
        restart_callback=restart_node,
        web_credentials_saved_callback=lambda: _on_web_credentials_saved(api, settings, logger),
        voice_plugin_provider=lambda: api.plugin_loader.instances.get("mediahub.voice_assistant"),
        voice_activity=api.activity,
        base_url=(f"http://127.0.0.1:{port}"),
    )

    tray.show_first_run_web_setup()
    tray.check_https_firewall_with_consent()

    try:
        logger.info("Tray-Oberfläche gestartet.")
        voice_restart.start_watcher(
            runtime,
            lambda request_id: restart_node(voice_request_id=request_id),
            voice_restart_stop,
        )
        voice_release_restart.start_watcher(
            runtime,
            lambda request_id: restart_node(regular_voice_request_id=request_id),
            voice_restart_stop,
        )
        api.voice_restart_available = True
        tray.run()
    except Exception:
        logger.exception("Unbehandelter Fehler im Windows Compute Node.")
        raise
    finally:
        stop_node()
        logging.shutdown()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
