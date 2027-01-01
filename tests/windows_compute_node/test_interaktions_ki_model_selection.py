import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from windows_compute_node.plugins.installer import PluginInstallError
from windows_compute_node.service.api_server import ComputeNodeAPI


class ModelPlanTests(unittest.TestCase):
    def test_plan_and_multipart_download(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            api = ComputeNodeAPI.__new__(ComputeNodeAPI)
            model_id = "qwen3_8b_q4_k_m"
            chunks = [b"01234", b"56789"]

            def digest(data):
                return hashlib.sha256(data).hexdigest()

            filename = "eight.zip"
            parts = [
                {"package": filename + f".part{i:03d}", "size": len(data), "sha256": digest(data)}
                for i, data in enumerate(chunks, 1)
            ]
            manifest = {
                "tool": "interaktions-ki",
                "status": "release",
                "installation": "local-only-explicit-approval",
                "runtime": {"packages": {"cpu": {"package": "cpu.zip", "sha256": digest(b"cpu")}}},
                "models": {
                    model_id: {
                        "package": filename,
                        "sha256": digest(b"".join(chunks)),
                        "gguf_file": "Qwen3-8B-Q4_K_M.gguf",
                        "size": 10,
                        "multipart": True,
                        "parts": parts,
                    }
                },
            }
            data = {
                "interaktions-ki-models-v2-manifest.json": json.dumps(manifest).encode(),
                **{part["package"]: chunk for part, chunk in zip(parts, chunks, strict=False)},
            }
            api._download_interaktions_ki_asset = Mock(
                side_effect=lambda name, target: target.write_bytes(data[name])
            )
            with patch("subprocess.run", side_effect=OSError):
                with self.assertRaises(PluginInstallError):
                    api._stage_interaktions_ki_tools(base, "cpu")
                api._download_interaktions_ki_asset.assert_not_called()
                plan = api._stage_interaktions_ki_tools(base, "cpu", model_id)
            self.assertEqual(plan["model_id"], model_id)
            self.assertEqual(api._download_interaktions_ki_asset.call_count, 1)
            item = plan["packages"]["model"]
            api._download_interaktions_ki_package(item)
            self.assertEqual(Path(item["path"]).read_bytes(), b"".join(chunks))
            self.assertFalse(list(base.glob("*.part*")))
            self.assertEqual(api._download_interaktions_ki_asset.call_count, 3)
            Path(item["path"]).unlink()
            data[parts[0]["package"]] = b"wrong"
            with self.assertRaises(PluginInstallError):
                api._download_interaktions_ki_package(item)


def test_invalid_active_config_never_authorizes_removal(tmp_path):
    api = ComputeNodeAPI.__new__(ComputeNodeAPI)
    api.runtime_dir = tmp_path
    base = tmp_path / "plugin_runtimes/interaktions_ki"
    base.mkdir(parents=True)
    path = base / "launch_config.json"
    for value in (
        [],
        {
            "schema": 1,
            "approved": True,
            "profile": "cpu",
            "model_id": "qwen3_1_7b_q8_0",
            "model_file": "wrong.gguf",
        },
    ):
        path.write_text(json.dumps(value))
        assert api.interaktions_ki_model_options()["configured_model"] is None
