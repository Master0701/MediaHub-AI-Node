"""Cross-repository integration with real Node/loader/adapter, synthetic GGUF and HTTP."""

from __future__ import annotations

import hashlib
import io
import json
import sys
import zipfile
from pathlib import Path

import pytest

from windows_compute_node.plugins.installer import PluginInstallError
from windows_compute_node.service.api_server import INTERAKTIONS_MODEL_FILES, ComputeNodeAPI


def test_install_switch_remove(tmp_path, monkeypatch):
    projects = Path(__file__).resolve().parents[3]
    plugin_source = next(
        (
            p / "ai_node_plugins/interaktions_ki"
            for p in (projects / "MediaHub-Plugins", projects / "MediaHub_Plugins")
            if (p / "ai_node_plugins/interaktions_ki/plugin.json").is_file()
        ),
        None,
    )
    if plugin_source is None:
        pytest.skip("Full MediaHub-Plugins sibling repository required")

    def checksum(data):
        return hashlib.sha256(data).hexdigest()

    def archive(member, data):
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w") as out:
            out.writestr(member, data)
        return stream.getvalue()

    package = io.BytesIO()
    with zipfile.ZipFile(package, "w") as out:
        for path in sorted(plugin_source.iterdir()):
            if path.is_file() and path.suffix in (".py", ".json", ".txt", ".md"):
                out.write(path, "mediahub.interaktions_ki/" + path.name)
    payload = package.getvalue()
    digest = checksum(payload)
    official = {
        "tool": "interaktions-ki",
        "status": "release",
        "installation": "local-only-explicit-approval",
        "runtime": {"packages": {}},
        "models": {},
    }
    assets = {"cpu.zip": archive("llama-server.exe", b"fixture only")}
    official["runtime"]["packages"]["cpu"] = {
        "package": "cpu.zip",
        "sha256": checksum(assets["cpu.zip"]),
    }
    for mid, filename in INTERAKTIONS_MODEL_FILES.items():
        name = mid + ".zip"
        zipped = archive(filename, b"GGUFfixture-not-real")
        chunks = [zipped[:50], zipped[50:]]
        parts = []
        for i, chunk in enumerate(chunks, 1):
            part = f"{name}.part{i:03d}"
            assets[part] = chunk
            parts.append({"package": part, "sha256": checksum(chunk), "size": len(chunk)})
        official["models"][mid] = {
            "package": name,
            "gguf_file": filename,
            "size": len(zipped),
            "sha256": checksum(zipped),
            "multipart": True,
            "parts": parts,
        }
    assets["interaktions-ki-models-v2-manifest.json"] = json.dumps(official).encode()
    runtime = tmp_path / "runtime"
    monkeypatch.setenv("MEDIAHUB_COMPUTE_RUNTIME", str(runtime))
    api = ComputeNodeAPI(runtime)
    monkeypatch.setattr(api.interaktions_ki_web, "start", lambda: None)
    monkeypatch.setattr(api.interaktions_ki_web, "stop", lambda: None)
    requests = []

    def download(name, target):
        requests.append(name)
        target.write_bytes(assets[name])

    monkeypatch.setattr(api, "_download_interaktions_ki_asset", download)

    old, new = "qwen3_1_7b_q8_0", "qwen3_8b_q4_k_m"

    def plan(mid, replace):
        requests.clear()
        result = api.create_install_plan(
            "test.mhaiplugin",
            payload,
            digest,
            replace,
            interaktions_ki_profile="cpu",
            interaktions_ki_model=mid,
        )
        assert requests == ["interaktions-ki-models-v2-manifest.json"]
        return result["plan_id"]

    try:
        # Approved install, actual plugin loader and adapter. Test payload is not real llama.
        initial = api.confirm_install_plan(plan(old, False), digest)
        assert initial["installed"]
        assert api.interaktions_ki_model_options()["configured_model"] == old
        worker = api.workers.find_for_job("chat", worker_id="mediahub.interaktions_ki.worker")
        assert worker and callable(worker["handler"].activate_model_under_maintenance)
        previous_module = sys.modules["auto_server"]

        original_reload = api.reload_plugins

        def reload_with_fake_inference():
            result = original_reload()
            worker = api.workers.find_for_job("chat", worker_id="mediahub.interaktions_ki.worker")
            assert worker
            env = worker["handler"].__globals__
            auto_server = sys.modules["auto_server"]
            assert auto_server is not previous_module
            # Only replace executable launch and HTTP transport/backend evidence.
            monkeypatch.setitem(env, "ensure_running", lambda *a, **k: None)
            monkeypatch.setitem(
                env,
                "backend_evidence",
                lambda *a: {
                    "backend_used": "cpu",
                    "backend_verified": True,
                    "model_used": auto_server.configured_model(runtime),
                },
            )

            class Response(io.BytesIO):
                status = 200

            monkeypatch.setattr(
                env["urllib"].request,
                "urlopen",
                lambda *a, **k: Response(
                    b'{"choices":[{"message":{"role":"assistant","content":"Test"},"finish_reason":"stop"}]}'
                ),
            )
            return result

        monkeypatch.setattr(api, "reload_plugins", reload_with_fake_inference)
        second = plan(new, True)
        with pytest.raises(PluginInstallError):
            api.remove_interaktions_model(old)
        result = api.confirm_install_plan(second, digest)
        assert result["installation_steps"][0]["model_activation"]["model_load_verified"]
        assert api.interaktions_ki_model_options()["configured_model"] == new
        with pytest.raises(PluginInstallError):
            api.remove_interaktions_model(new)
        assert api.remove_interaktions_model(old)["removed"]
        options = api.interaktions_ki_model_options()
        assert {row["id"]: row["present"] for row in options["models"]}[new]
        assert not {row["id"]: row["present"] for row in options["models"]}[old]
        assert not list(api._install_plan_dir.iterdir())
    finally:
        api.shutdown_plugins()
        api._forget_interaktions_modules()
