"""Tiny fixture stores: actual bind/registration, no real runtime or inference."""

import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from windows_compute_node.plugins.installer import ComputePluginInstaller, PluginInstallError
from windows_compute_node.runtime_support import voice_install_control as control
from windows_compute_node.runtime_support import voice_lifecycle as life
from windows_compute_node.runtime_support import voice_models as models
from windows_compute_node.runtime_support import voice_private_registration as reg


class MaintenanceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.inst = ComputePluginInstaller(plugin_root=self.base / "plugins")
        self.target = self.inst.plugin_root / reg.PLUGIN
        for key, version in reg.DEPENDENCIES.items():
            folder = self.inst.plugin_root / key
            folder.mkdir()
            (folder / "plugin.json").write_text(
                json.dumps({"id": key, "version": ".".join(map(str, version))}), encoding="utf-8"
            )
        self.python = self.base / "private_python" / life.PYTHON_FOLDER / "python.exe"
        self.python.parent.mkdir(parents=True)
        self.python.write_bytes(b"not executable; fixture")
        for name in (life.RUNTIME, life.MODELS):
            root = self.base / name
            root.mkdir()
            (root / "fixture.txt").write_bytes(b"retain me")
        self.binding = {
            "schema": 1,
            "scope": models.ACK,
            "pins": life._pins(),
            "owners": [life.OWNER],
            "snapshots": {n: life._snapshot(self.base / n) for n in (life.RUNTIME, life.MODELS)},
        }
        life._write(self.base, self.binding)
        self.package = self.base / "candidate.mhaiplugin"
        manifest = {
            "id": reg.PLUGIN,
            "name": "Voice",
            "version": "0.1.0-dev",
            "type": "worker",
            "api_version": "1",
            "entrypoint": "plugin:MediaHubVoiceAssistantPlugin",
            "enabled_by_default": False,
            "package_stage": "inspection_only",
            "targets": ["windows_compute"],
            "platforms": ["windows-amd64"],
            "catalog": {"auto_install": False, "visible": False},
            "dependencies": [
                {"id": k, "minimum_version": ".".join(map(str, v))}
                for k, v in reg.DEPENDENCIES.items()
            ],
        }
        with zipfile.ZipFile(self.package, "w") as archive:
            archive.writestr(reg.PLUGIN + "/plugin.json", json.dumps(manifest))
            archive.writestr(reg.PLUGIN + "/plugin.py", "# fixture")
            archive.writestr(reg.PLUGIN + "/mediahub_voice_core/__init__.py", "")
        self.args = dict(
            package_sha256=reg._digest(self.package),
            runtime_root=self.base,
            managed_python=self.python,
            approved=True,
            node_stopped=True,
            license_ack=models.ACK,
        )
        health = patch.object(life, "_verify", return_value=None)
        health.start()
        self.addCleanup(health.stop)

    def activate(self, **kw):
        return self.inst.activate_prepared_voice_dev(self.package, **dict(self.args, **kw))

    def deactivate(self, **kw):
        return self.inst.deactivate_voice_dev_local(**dict(self.args, **kw))

    def unchanged_stores(self):
        self.assertEqual(life._read(self.base), self.binding)
        for name, snap in self.binding["snapshots"].items():
            self.assertEqual(life._snapshot(self.base / name), snap)
        self.assertFalse((self.base / ".voice-local-maintenance.lock").exists())

    def test_roundtrip_and_idempotence(self):
        self.assertEqual(self.activate()["status"], "registered_for_next_start")
        self.assertEqual(
            reg.verify_registration(self.target)["package_sha256"], self.args["package_sha256"]
        )
        self.assertEqual(self.activate()["status"], "already_registered")
        self.assertEqual(self.deactivate()["status"], "unregistered_stores_retained")
        self.assertEqual(self.deactivate()["status"], "already_unregistered")
        self.assertFalse(life._active(self.base))
        self.assertFalse(self.target.exists())
        self.unchanged_stores()
        self.assertEqual(self.activate()["status"], "registered_for_next_start")

    def test_bad_approval_and_hash_do_not_write(self):
        for kw in (
            {"approved": False},
            {"node_stopped": False},
            {"license_ack": None},
            {"package_sha256": "0" * 64},
        ):
            with self.assertRaises(ValueError):
                self.activate(**kw)
        self.assertFalse(life._active(self.base))
        self.assertFalse(self.target.exists())
        self.unchanged_stores()

    def test_refuse_legacy_runtime(self):
        (self.base / "voice_reviewed_runtime").mkdir()
        with self.assertRaises(ValueError):
            self.activate()
        self.assertFalse(life._active(self.base))
        self.unchanged_stores()

    def test_registration_failure_restores_binding(self):
        with patch.object(
            self.inst, "register_voice_private_candidate", side_effect=PluginInstallError("fixture")
        ):
            with self.assertRaises(control.VoiceMaintenanceError) as ctx:
                self.activate()
        self.assertFalse(ctx.exception.recovery_required)
        self.assertFalse(life._active(self.base))
        self.assertFalse(self.target.exists())
        self.unchanged_stores()

    def test_preexisting_binding_retained_on_failure(self):
        self.inst.bind_voice_dev_bundle(
            runtime_root=self.base,
            managed_python=self.python,
            approved=True,
            node_stopped=True,
            license_ack=models.ACK,
        )
        with patch.object(
            self.inst, "register_voice_private_candidate", side_effect=PluginInstallError("fixture")
        ):
            with self.assertRaises(control.VoiceMaintenanceError) as ctx:
                self.activate()
        self.assertFalse(ctx.exception.recovery_required)
        self.assertTrue(life._active(self.base))
        self.unchanged_stores()

    def test_unregistration_failure_restores_binding(self):
        self.activate()
        with patch.object(
            self.inst, "unregister_voice_private_candidate", side_effect=OSError("fixture")
        ):
            with self.assertRaises(control.VoiceMaintenanceError) as ctx:
                self.deactivate()
        self.assertFalse(ctx.exception.recovery_required)
        self.assertTrue(life._active(self.base))
        reg.verify_registration(self.target)
        self.unchanged_stores()

    def test_partial_removal_refuses_reactivation(self):
        self.activate()

        def fail(**_):
            (self.target / "plugin.py").unlink()
            raise OSError("fixture")

        with patch.object(self.inst, "unregister_voice_private_candidate", side_effect=fail):
            with self.assertRaises(control.VoiceMaintenanceError) as ctx:
                self.deactivate()
        self.assertTrue(ctx.exception.recovery_required)
        self.assertFalse(life._active(self.base))
        self.unchanged_stores()

    def test_existing_tampered_plugin_preserved(self):
        self.activate()
        (self.target / "plugin.py").write_bytes(b"modified")
        with self.assertRaises(ValueError):
            self.deactivate()
        self.assertEqual((self.target / "plugin.py").read_bytes(), b"modified")
        self.assertTrue(life._active(self.base))
        self.unchanged_stores()

    def test_dependent_plugin_blocks_removal(self):
        self.activate()
        folder = self.inst.plugin_root / "other"
        folder.mkdir()
        (folder / "plugin.json").write_text(
            json.dumps({"dependencies": [{"id": reg.PLUGIN}]}), encoding="utf-8"
        )
        with self.assertRaises(control.VoiceMaintenanceError) as ctx:
            self.deactivate()
        self.assertFalse(ctx.exception.recovery_required)
        self.assertTrue(life._active(self.base))
        self.unchanged_stores()

    def test_composite_install_uses_existing_preparation(self):
        with patch.object(
            self.inst, "prepare_voice_dev_bundle", return_value={"prepared": True}
        ) as prep:
            result = self.inst.install_voice_dev_local(
                self.package, archives={}, sources={}, cuda=False, voice="jarvis-high", **self.args
            )
        prep.assert_called_once()
        self.assertTrue(result["registration"]["registered"])
        self.assertFalse(result["node_started"])
        self.assertFalse(result["production_ready"])
        self.unchanged_stores()

    def test_lock_and_public_install_remain_blocked(self):
        lock = self.base / ".voice-local-maintenance.lock"
        lock.write_text("busy")
        with self.assertRaises(FileExistsError):
            self.activate()
        self.assertEqual(lock.read_text(), "busy")
        lock.unlink()
        with self.assertRaisesRegex(
            PluginInstallError, "Produktionsinstallation noch nicht freigegeben"
        ):
            self.inst.install(self.package)
        self.unchanged_stores()


if __name__ == "__main__":
    unittest.main()
