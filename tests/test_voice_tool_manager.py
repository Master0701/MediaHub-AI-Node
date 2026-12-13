import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from windows_compute_node.plugins.installer import ComputePluginInstaller
from windows_compute_node.runtime_support import voice_lifecycle as life
from windows_compute_node.runtime_support import voice_runtime as rt
from windows_compute_node.runtime_support import voice_tool_manager as manager


class ToolManagerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()

    def test_cpu_plan(self):
        p = manager.installation_plan()
        self.assertEqual({x["id"] for x in p["packages"]}, {"voice-piper", "voice-wake"})
        self.assertEqual(p["prerequisites"], ["python-runtime"])
        self.assertEqual(len(p["models"]), 7)
        self.assertFalse(p["production_install_enabled"])

    def test_cuda_plan(self):
        p = manager.installation_plan(cuda=True)
        self.assertEqual(len(p["packages"]), 3)
        self.assertTrue(p["cuda_requires_fresh_managed_root_if_cpu_only"])
        self.assertEqual(p["package_bytes"], 1972068518)

    def test_bad_selection(self):
        with self.assertRaises(ValueError):
            manager.installation_plan(cuda="false")

    def test_empty_read_only(self):
        r = manager.inventory(self.base)
        self.assertFalse(r["python_present"])
        self.assertFalse(r["health_verified"])
        self.assertEqual(r["owners"], [])
        self.assertEqual(len(r["models"]), 7)
        self.assertTrue(all(x["status"] == "missing" for x in r["models"]))
        self.assertEqual(list(self.base.iterdir()), [])

    def test_active_lock(self):
        (self.base / ".voice-managed.lock").touch()
        r = manager.inventory(self.base)
        self.assertTrue(r["busy"])
        self.assertIsNone(r["owners"])
        self.assertFalse(r["profiles"])

    def test_receipt_not_health(self):
        root = self.base / life.RUNTIME / "piper"
        exe = root / "venv/Scripts/python.exe"
        exe.parent.mkdir(parents=True)
        exe.touch()
        managed = self.base / "private_python" / life.PYTHON_FOLDER / "python.exe"
        (root / "runtime_receipt.json").write_text(
            json.dumps(rt._marker("piper", managed, rt.ARCHIVES["piper"]))
        )
        with patch.object(rt, "_health", side_effect=AssertionError("must not launch")):
            r = manager.inventory(self.base)
        row = r["profiles"]["voice-piper"]
        self.assertEqual(row["receipt"], "receipt_matches")
        self.assertTrue(row["python_present"])
        self.assertFalse(row["installed_verified"])

    def test_invalid_receipt(self):
        root = self.base / life.RUNTIME / "piper"
        root.mkdir(parents=True)
        (root / "runtime_receipt.json").write_text("{}")
        self.assertEqual(
            manager.inventory(self.base)["profiles"]["voice-piper"]["receipt"], "invalid_receipt"
        )

    def test_corrupt_registry(self):
        (self.base / life.BINDING).write_text("{}")
        r = manager.inventory(self.base)
        self.assertIsNone(r["owners"])
        self.assertTrue(r["errors"])

    def test_installer_integration(self):
        installer = ComputePluginInstaller(plugin_root=self.base / "plugins")
        self.assertFalse(installer.get_voice_installation_plan()["production_install_enabled"])
        self.assertFalse(
            installer.get_voice_local_status(runtime_root=self.base)["health_verified"]
        )

    def test_ownership_opt_in(self):
        with patch.object(life, "_snapshot", side_effect=AssertionError("must not scan")):
            self.assertEqual(manager.inventory(self.base)["ownership"][life.RUNTIME], "not_owned")
