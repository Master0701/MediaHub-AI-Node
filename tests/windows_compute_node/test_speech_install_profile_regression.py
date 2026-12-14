"""Regression: regular install plan chooses the real target's Speech profile.

Hardware and pip/archives are simulated. No live CUDA or network download.
The real API, dependency resolver and installer are used on temporary packages.
"""
from __future__ import annotations

import hashlib
import json
import os
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from windows_compute_node.plugins import installer as installer_module
from windows_compute_node.plugins.installer import PluginInstallError
from windows_compute_node.runtime_support import python_runtime, speech_release_assets
from windows_compute_node.service import api_server

SPEECH = "mediahub.speech_to_text"
CUDA_PACKAGES = [
    "nvidia-cublas-cu12==12.6.4.1",
    "nvidia-cudnn-cu12==9.10.2.21",
    "nvidia-cuda-runtime-cu12==12.6.77",
]
NVIDIA = {"kind": "gpu", "vendor": "NVIDIA", "backend_family": ["cuda"], "detected": True}
AMD = {"kind": "gpu", "vendor": "AMD", "backend_family": ["rocm", "directml"]}
INTEL = {"kind": "gpu", "vendor": "Intel", "backend_family": ["openvino"]}


@pytest.mark.parametrize(("devices", "requested", "expected"), [
    ([NVIDIA], None, "cuda"), ([NVIDIA], "auto", "cuda"),
    ([NVIDIA], "cpu", "cpu"), ([], "cuda", "cuda"),
    ([], None, "cpu"), ([AMD], None, "cpu"), ([INTEL], "auto", "cpu"),
    ([{**NVIDIA, "available": False}], None, "cpu"),
    ([{**NVIDIA, "detected": False}], None, "cpu"),
    ([{**NVIDIA, "backend_family": " CUDA "}], None, "cuda"),
    ([{"kind": "discrete_gpu", "vendor": "NVIDIA"}], None, "cuda"),
    ([{**NVIDIA, "kind": "npu"}], None, "cpu"),
    ([{**NVIDIA, "backend_family": []}], None, "cpu"),
])
def test_select_speech_profile(monkeypatch, devices, requested, expected):
    monkeypatch.setattr(api_server, "get_capabilities", lambda: {"accelerators": devices})
    assert api_server.resolve_speech_install_profile(SPEECH, requested) == expected


@pytest.mark.parametrize("plugin", ["mediahub.voice_assistant", "mediahub.gliner",
                                    "mediahub.interaktions_ki", "mediahub.smolvlm2",
                                    "mediahub.python_runtime", "test.plugin"])
def test_other_plugins_unchanged(monkeypatch, plugin):
    detector = Mock(side_effect=AssertionError("Hardwareabfrage nur fuer Speech auto"))
    monkeypatch.setattr(api_server, "get_capabilities", detector)
    assert api_server.resolve_speech_install_profile(plugin, None) == "cpu"
    assert api_server.resolve_speech_install_profile(plugin, "cpu") == "cpu"
    detector.assert_not_called()


def test_invalid_profile_not_silently_accepted():
    for plugin, requested in [(SPEECH, ""), (SPEECH, "gpu"), ("test.plugin", "cuda"),
                              ("test.plugin", "auto")]:
        with pytest.raises(PluginInstallError):
            api_server.resolve_speech_install_profile(plugin, requested)


# A lightweight substitute for plugin runtime.py; the real installer must
# invoke its existing CUDA install and readiness contract. Files are isolated
# and the CUDA markers never represent a real GPU or DLL test.
RUNTIME_FIXTURE = '''from pathlib import Path
from windows_compute_node.runtime_support import speech_release_assets
CUDA_RUNTIME_PACKAGES = {packages!r}

def inspect_cuda_runtime(root):
    return {{"ready": (Path(root) / "fixture_cuda_ready").is_file()}}

def install_cuda_dependencies(root):
    speech_release_assets.pip_arguments("cuda")
    (Path(root) / "fixture_cuda_ready").write_text("mock", encoding="ascii")
    return inspect_cuda_runtime(root)
'''


def make_package(root, *, ready=True):
    path = root / "Speech.mhaiplugin"
    manifest = {
        "id": SPEECH, "name": "Speech fixture", "version": "0.1.4",
        "type": "worker", "entrypoint": "plugin.py", "targets": ["windows_compute"],
        "runtime": {"isolated": True, "dependencies": ["faster-whisper==1.2.1"],
                    "cuda_dependencies": CUDA_PACKAGES},
    }
    code = RUNTIME_FIXTURE.format(packages=tuple(CUDA_PACKAGES))
    if not ready:
        code = code.replace('return inspect_cuda_runtime(root)', 'return {"ready": False}')
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("plugin.json", json.dumps(manifest))
        archive.writestr("plugin.py", "def register(context):\n    pass\n")
        archive.writestr("runtime.py", code)
    return path


@pytest.fixture
def fake_install(monkeypatch, tmp_path):
    root = tmp_path / "node"
    monkeypatch.setenv("MEDIAHUB_COMPUTE_RUNTIME", str(root))
    monkeypatch.delenv("MEDIAHUB_OFFLINE_ASSET_MANIFEST", raising=False)
    api = api_server.ComputeNodeAPI(root)
    # Actual install plan and installer remain in use. Simulate only runtime
    # provisioning side effects, plugin registration and hardware evidence.
    monkeypatch.setattr(api, "reload_plugins", lambda: [{"plugin_id": SPEECH, "loaded": True}])
    base = tmp_path / "base-python"
    base.touch()
    monkeypatch.setattr(python_runtime, "require_python", lambda: base)
    runtime = root / "plugin_runtimes" / "speech_to_text"
    exe_rel = Path("Scripts/python.exe") if os.name == "nt" else Path("bin/python")
    pip_calls = []

    def fake_run(command, **kwargs):
        if command[1:3] == ["-m", "venv"]:
            python = Path(command[3]) / exe_rel
            python.parent.mkdir(parents=True, exist_ok=True)
            python.touch()
        if command[1:4] == ["-m", "pip", "install"]:
            pip_calls.append((command, kwargs))
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(installer_module.subprocess, "run", fake_run)
    sources = Mock(side_effect=lambda profile: ["--no-index", "--find-links", "fixture-" + profile])
    monkeypatch.setattr(speech_release_assets, "pip_arguments", sources)
    yield api, runtime, exe_rel, sources, pip_calls
    api.shutdown_plugins()


@pytest.mark.parametrize(("devices", "requested", "expected"), [
    ([NVIDIA], None, "cuda"), ([NVIDIA], "auto", "cuda"),
    ([NVIDIA], "cpu", "cpu"), ([], None, "cpu"), ([AMD], None, "cpu"),
])
def test_regular_install_plan_and_real_installer(fake_install, monkeypatch, tmp_path,
                                                devices, requested, expected):
    api, runtime, _, sources, pip_calls = fake_install
    monkeypatch.setattr(api_server, "get_capabilities", lambda: {"accelerators": devices})
    package = make_package(tmp_path)
    payload = package.read_bytes()
    digest = hashlib.sha256(payload).hexdigest()
    plan = api.create_install_plan(package.name, payload, digest, False, requested)
    assert plan["plan"]["speech_install_profile"] == expected
    assert plan["plan"]["speech_runtime_asset"] == speech_release_assets.PINS["wheels"][
        "gpu" if expected == "cuda" else "cpu"]["asset"]
    assert plan["plan"]["speech_cuda_packages"] == (CUDA_PACKAGES if expected == "cuda" else [])
    # Planning is read-only; the exact chosen profile is frozen at approval.
    sources.assert_not_called()
    assert not runtime.exists()
    monkeypatch.setattr(api_server, "get_capabilities", lambda: {"accelerators": []})
    with pytest.raises(PluginInstallError):
        api.confirm_install_plan(plan["plan_id"], "0" * 64)
    sources.assert_not_called()
    result = api.confirm_install_plan(plan["plan_id"], digest)
    assert result["installed"] is True
    status = result["installation_steps"][-1]["plugin"]["python_runtime"]
    assert status["install_profile"] == expected
    assert status["ready"] is True
    assert len(pip_calls) == 1
    assert "fixture-" + expected in pip_calls[0][0]
    if expected == "cuda":
        assert status["cuda"]["ready"] is True
        assert [x.args[0] for x in sources.call_args_list] == ["cuda", "cuda"]
    else:
        assert "cuda" not in status
        sources.assert_called_once_with("cpu")


def test_upgrade_existing_cpu_runtime_preserves_models(fake_install, monkeypatch, tmp_path):
    api, runtime, exe_rel, sources, pip_calls = fake_install
    package = make_package(tmp_path)
    payload = package.read_bytes()
    digest = hashlib.sha256(payload).hexdigest()
    monkeypatch.setattr(api_server, "get_capabilities", lambda: {"accelerators": [NVIDIA]})
    cpu = api.create_install_plan(package.name, payload, digest, False, "cpu")
    api.confirm_install_plan(cpu["plan_id"], digest)
    python = runtime / "venv" / exe_rel
    python.write_bytes(b"existing interpreter")
    model = runtime / "models" / "existing-model.bin"
    model.parent.mkdir(parents=True)
    model.write_bytes(b"preserve model")
    sources.reset_mock()
    pip_calls.clear()
    upgrade = api.create_install_plan(package.name, payload, digest, True)
    result = api.confirm_install_plan(upgrade["plan_id"], digest)
    status = result["installation_steps"][-1]["plugin"]["python_runtime"]
    assert status["reused"] is True and status["cuda"]["ready"] is True
    assert python.read_bytes() == b"existing interpreter"
    assert model.read_bytes() == b"preserve model"
    assert not pip_calls
    sources.assert_called_once_with("cuda")


def test_cuda_not_ready_cannot_report_success(fake_install, monkeypatch, tmp_path):
    api, _, _, _, _ = fake_install
    package = make_package(tmp_path, ready=False)
    payload = package.read_bytes()
    digest = hashlib.sha256(payload).hexdigest()
    monkeypatch.setattr(api_server, "get_capabilities", lambda: {"accelerators": [NVIDIA]})
    plan = api.create_install_plan(package.name, payload, digest, False)
    with pytest.raises(PluginInstallError, match="CUDA-DLL-Pruefung"):
        api.confirm_install_plan(plan["plan_id"], digest)
    assert not (api.plugin_installer.plugin_root / SPEECH).exists()


def test_automatic_profile_matches_unchanged_speech_execution(monkeypatch):
    import importlib.util

    node_root = Path(__file__).resolve().parents[2]
    plugins = Path(
        os.environ.get("MEDIAHUB_PLUGINS_SOURCE") or node_root.parent / "MediaHub-Plugins"
    )
    path = plugins / "ai_node_plugins" / "speech_to_text" / "execution.py"
    if not path.is_file():
        pytest.skip("Pinned Speech source is not available in this checkout")
    spec = importlib.util.spec_from_file_location("speech_execution_regression", path)
    assert spec is not None and spec.loader is not None
    execution = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(execution)
    for devices in ([], [NVIDIA], [AMD], [INTEL], [AMD, NVIDIA],
                    [{**NVIDIA, "available": False}], [{**NVIDIA, "detected": False}],
                    [{**NVIDIA, "backend_family": " CUDA "}],
                    [{"kind": "discrete_gpu", "vendor": "NVIDIA"}],
                    [{**NVIDIA, "kind": "npu"}], [{**NVIDIA, "backend_family": []}]):
        caps = {"accelerators": devices}
        monkeypatch.setattr(api_server, "get_capabilities", Mock(return_value=caps))
        expected = execution.choose_backend(execution={"mode": "auto"}, capabilities=caps)
        assert api_server.resolve_speech_install_profile(SPEECH, None) == expected["backend"]


@pytest.mark.parametrize("header_profile", [None, "auto", "cpu", "cuda"])
def test_profile_header_real_http_install(fake_install, monkeypatch, tmp_path, header_profile):
    from http.server import ThreadingHTTPServer
    from threading import Thread
    from urllib.request import Request, urlopen

    api, _, _, sources, _ = fake_install
    package = make_package(tmp_path)
    payload = package.read_bytes()
    digest = hashlib.sha256(payload).hexdigest()
    monkeypatch.setattr(api_server, "get_capabilities", lambda: {"accelerators": [NVIDIA]})

    class Handler(api_server.RequestHandler):
        pass

    Handler.api = api
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base_url = f"http://127.0.0.1:{server.server_port}"
        headers = {"Authorization": f"Bearer {api.api_token}", "X-Plugin-SHA256": digest}
        try:
            # Test the released client (no header) and the corrected explicit auto.
            plan_headers = {**headers, "X-Plugin-Filename": package.name,
                            "Content-Type": "application/octet-stream"}
            if header_profile is not None:
                plan_headers["X-Speech-Install-Profile"] = header_profile
            req = Request(base_url + "/plugins/plan", data=payload, method="POST",
                          headers=plan_headers)
            with urlopen(req, timeout=5) as response:
                plan = json.loads(response.read())
            expected = "cpu" if header_profile == "cpu" else "cuda"
            assert plan["plan"]["speech_install_profile"] == expected
            sources.assert_not_called()
            req = Request(base_url + f"/plugins/plan/{plan['plan_id']}/confirm",
                          data=b"", method="POST", headers=headers)
            with urlopen(req, timeout=5) as response:
                result = json.loads(response.read())
            assert result["installed"] is True
            status = result["installation_steps"][-1]["plugin"]["python_runtime"]
            assert status["install_profile"] == expected and status["ready"] is True
            if expected == "cuda":
                assert status["cuda"]["ready"] is True
        finally:
            server.shutdown()
            thread.join(timeout=5)
