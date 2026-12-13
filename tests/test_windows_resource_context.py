import json
import tempfile
import unittest
from pathlib import Path

from windows_compute_node.plugins.loader import ComputePluginLoader
from windows_compute_node.workers.registry import WorkerRegistry


class ContextTests(unittest.TestCase):
    def check_context(self, manager):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "probe"
            path.mkdir()
            (path / "plugin.json").write_text(
                json.dumps(
                    {
                        "id": "probe",
                        "version": "1",
                        "type": "provider",
                        "entrypoint": "plugin:Probe",
                    }
                )
            )
            (path / "plugin.py").write_text(
                "class Probe:\n    def register(self, context):\n        self.context = context\n"
            )
            for _ in range(2):
                loader = ComputePluginLoader(
                    plugin_root=Path(tmp), workers=WorkerRegistry(), resource_manager=manager
                )
                result = loader.load_plugin(path)
                self.assertTrue(result["loaded"])
                json.dumps(result)
                context = loader.instances["probe"].context
                if manager is None:
                    self.assertNotIn("resource_manager", context)
                else:
                    self.assertIs(context["resource_manager"], manager)

    def test_shared(self):
        self.check_context(object())

    def test_legacy(self):
        self.check_context(None)
