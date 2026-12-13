import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from windows_compute_node.service import voice_tool_api as api


class VoiceToolAPITest(unittest.TestCase):
    def make_api(self, root):
        return SimpleNamespace(
            runtime_dir=root,
            identity={"node_id": "node-a"},
            capabilities_info=lambda: {
                "cpu": {"available": True},
                "accelerators": [
                    {"kind": "gpu", "detected": True, "vendor": "NVIDIA", "name": "Test GPU"}
                ],
            },
        )

    def test_inventory_and_plan(self):
        with tempfile.TemporaryDirectory() as d:
            result = api.report(self.make_api(Path(d)), "cuda", "jarvis-medium")
            self.assertEqual(result["node_id"], "node-a")
            self.assertTrue(result["nvidia_detected"])
            self.assertFalse(result["cuda_inference_verified"])
            self.assertEqual(len(result["packages"]), 3)
            self.assertEqual(sum(len(x["files"]) for x in result["model_groups"]), 7)
            self.assertEqual(sum(x["bytes"] for x in result["model_groups"]), result["model_bytes"])
            self.assertNotIn(d, str(result))
            self.assertFalse(result["remote_mutation_enabled"])
            self.assertFalse(result["removal"]["allowed_now"])
            self.assertTrue(
                all(f["status"] == "missing" for g in result["model_groups"] for f in g["files"])
            )

    def test_cpu_plan(self):
        with tempfile.TemporaryDirectory() as d:
            result = api.report(self.make_api(Path(d)), "cpu", "jarvis-high")
            self.assertEqual(len(result["packages"]), 2)
            self.assertEqual(result["package_bytes"], 146910120)

    def test_legacy_models_separate(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "voice_reviewed_runtime").mkdir()
            result = api.report(self.make_api(root), "cpu", "jarvis-high")
            self.assertTrue(result["legacy_runtime_directory_present"])
            self.assertEqual(len(result["legacy_models"]), 7)
            self.assertTrue(all(x["status"] == "missing" for x in result["legacy_models"]))

    def test_auth_even_if_general_auth_disabled(self):
        h = Mock()
        h.api.token_store.validate.return_value = False
        api.handle_get(h, api.PREFIX + "cpu/jarvis-high")
        h._send_json.assert_called_once_with(401, {"error": "unauthorized"})
        h._require_auth.assert_not_called()

    def test_invalid_selection(self):
        h = Mock()
        h.api.token_store.validate.return_value = True
        h._require_auth.return_value = True
        api.handle_get(h, api.PREFIX + "cpu/../../unsafe")
        self.assertEqual(h._send_json.call_args.args[0], 400)

    def test_failure_does_not_expose_paths(self):
        h = Mock()
        h.api.token_store.validate.return_value = True
        h._require_auth.return_value = True
        with patch.object(api, "report", side_effect=ValueError("secret absolute path")):
            api.handle_get(h, api.PREFIX + "cpu/jarvis-high")
        h._send_json.assert_called_once_with(503, {"error": "voice_inventory_unavailable"})

    def test_busy(self):
        h = Mock()
        h.api.token_store.validate.return_value = True
        h._require_auth.return_value = True
        with api._LOCK:
            api.handle_get(h, api.PREFIX + "cpu/jarvis-high")
        self.assertEqual(h._send_json.call_args.args[0], 409)

    def test_dispatch(self):
        h = Mock()
        h.api.token_store.validate.return_value = True
        h._require_auth.return_value = True
        with patch.object(api, "report", return_value={"schema": 1}) as report:
            api.handle_get(h, api.PREFIX + "cpu/jarvis-high")
        report.assert_called_once_with(h.api, "cpu", "jarvis-high")
        h._send_json.assert_called_once_with(200, {"schema": 1})
