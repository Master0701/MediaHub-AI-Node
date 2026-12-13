import hashlib
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from windows_compute_node.plugins.installer import ComputePluginInstaller, PluginInstallError
from windows_compute_node.runtime_support import voice_lifecycle as life
from windows_compute_node.runtime_support import voice_models as m
from windows_compute_node.runtime_support import voice_private_registration as reg


class Models(unittest.TestCase):
    def test_group_selection(self):
        self.assertEqual(len(m.selected_assets(["jarvis-high"])), 2)
        self.assertEqual(len(m.selected_assets(["jarvis-medium", "wake"])), 5)
        self.assertEqual(len(m.selected_assets()), 7)
        for bad in ([], ["unknown"], ["wake", "wake"], "wake"):
            with self.assertRaises(ValueError):
                m.selected_assets(bad)

    def test_legacy_full_bundle_selection(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            src = base / "source"
            src.write_bytes(b"fixture")
            pins = [
                dict(
                    kind="piper",
                    path="tts/a/model.onnx",
                    bytes=7,
                    sha256=hashlib.sha256(b"fixture").hexdigest(),
                ),
                dict(
                    kind="wake",
                    path="hey.onnx",
                    bytes=7,
                    sha256=hashlib.sha256(b"fixture").hexdigest(),
                ),
            ]
            with patch.object(m, "ASSETS", pins):
                chosen = {m._key(x): x for x in pins}
                self.assertEqual(m.selected_assets(), chosen)
                result = m.prepare_dev(
                    base, {k: src for k in chosen}, approved=True, license_ack=m.ACK
                )
                self.assertEqual(len(result["assets"]), 2)
                _, expected = m.receipt_selection(base / "voice_managed_models/model_receipt.json")
                self.assertEqual(expected, chosen)

    def test_receipt_rejects_partial_group(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "model_receipt.json"
            keys = m.selected_assets(["jarvis-high"])
            key = next(iter(keys))
            spec = keys[key]
            p.write_text(
                json.dumps(
                    {
                        "schema": 1,
                        "scope": m.ACK,
                        "redistribution_approved": False,
                        "assets": {
                            key: {
                                "sha256": spec["sha256"],
                                "bytes": spec["bytes"],
                                "created_by_installer": True,
                            }
                        },
                    }
                )
            )
            with self.assertRaises(ValueError):
                m.receipt_selection(p)

    def test_prepare_selected_group(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            src = base / "source"
            src.write_bytes(b"fixture")
            pins = [
                dict(x, bytes=7, sha256=hashlib.sha256(b"fixture").hexdigest()) for x in m.ASSETS
            ]
            with patch.object(m, "ASSETS", pins):
                chosen = m.selected_assets(["jarvis-medium"])
                result = m.prepare_dev(
                    base,
                    {k: src for k in chosen},
                    approved=True,
                    license_ack=m.ACK,
                    groups=["jarvis-medium"],
                )
                self.assertEqual(len(result["assets"]), 2)
                doc, expected = m.receipt_selection(
                    base / "voice_managed_models/model_receipt.json"
                )
                self.assertEqual(set(expected), set(chosen))
                self.assertFalse((base / "voice_managed_models/piper/tts/jarvis-high").exists())
                with self.assertRaises(ValueError):
                    m.prepare_dev(
                        base, {}, approved=True, license_ack=m.ACK, groups=["jarvis-high"]
                    )


class GroupChanges(unittest.TestCase):
    def setUp(self):
        from windows_compute_node.runtime_support import voice_model_groups as groups

        self.groups = groups
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.src = self.base / "source"
        self.src.write_bytes(b"fixture")
        self.pin = patch.object(
            m,
            "ASSETS",
            [dict(x, bytes=7, sha256=hashlib.sha256(b"fixture").hexdigest()) for x in m.ASSETS],
        )
        self.pin.start()
        self.addCleanup(self.pin.stop)
        chosen = m.selected_assets(["jarvis-high", "wake"])
        m.prepare_dev(
            self.base,
            {k: self.src for k in chosen},
            approved=True,
            license_ack=m.ACK,
            groups=["jarvis-high", "wake"],
        )
        self.doc = {
            "schema": 1,
            "scope": m.ACK,
            "pins": life._pins(),
            "owners": [life.OWNER],
            "snapshots": {life.MODELS: life._snapshot(self.base / life.MODELS), life.RUNTIME: None},
        }
        life._write(self.base, self.doc)
        self.opts = dict(approved=True, node_stopped=True, license_ack=m.ACK)

    def test_change_add_remove_preserves_wake(self):
        wanted = ["jarvis-medium", "wake"]
        add = m.selected_assets(["jarvis-medium"])
        r = self.groups.change_groups(self.base, wanted, {k: self.src for k in add}, **self.opts)
        self.assertEqual(len(r["added"]), 2)
        self.assertEqual(len(r["removed"]), 2)
        self.assertEqual(
            set(m.receipt_selection(self.base / life.MODELS / "model_receipt.json")[1]),
            set(m.selected_assets(wanted)),
        )
        self.assertEqual(
            life._read(self.base)["snapshots"][life.MODELS], life._snapshot(self.base / life.MODELS)
        )
        self.assertFalse(any(self.base.glob(".voice-model-transaction-*")))

    def test_shared_or_active_refused(self):
        self.doc["owners"] = [life.OWNER, "other.consumer"]
        life._write(self.base, self.doc)
        with self.assertRaises(ValueError):
            self.groups.change_groups(self.base, ["wake"], {}, **self.opts)
        self.doc["owners"] = [life.OWNER]
        life._write(self.base, self.doc)
        (self.base / life.ACTIVE).write_text(json.dumps(life.ACTIVE_DOC))
        with self.assertRaises(ValueError):
            self.groups.change_groups(self.base, ["wake"], {}, **self.opts)

    def test_rollback_on_binding_failure(self):
        before = life._snapshot(self.base / life.MODELS)
        with patch.object(life, "_write", side_effect=OSError("simulated")):
            with self.assertRaises(OSError):
                self.groups.change_groups(self.base, ["wake"], {}, **self.opts)
        self.assertEqual(life._snapshot(self.base / life.MODELS), before)
        self.assertEqual(life._read(self.base), self.doc)
        self.assertFalse(any(self.base.glob(".voice-model-transaction-*")))

    def test_modified_files_and_wrong_sources_refused(self):
        with self.assertRaises(ValueError):
            self.groups.change_groups(self.base, ["jarvis-medium"], {}, **self.opts)
        (self.base / life.MODELS / "piper/tts/jarvis-high/model.onnx").write_bytes(b"changed")
        with self.assertRaises(ValueError):
            self.groups.change_groups(self.base, ["wake"], {}, **self.opts)


class Registration(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.inst = ComputePluginInstaller(plugin_root=self.base / "plugins")
        for k, ver in reg.DEPENDENCIES.items():
            p = self.inst.plugin_root / k
            p.mkdir()
            (p / "plugin.json").write_text(
                json.dumps({"id": k, "version": ".".join(map(str, ver))})
            )
        self.manifest = {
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
        self.package = self.base / "candidate.mhaiplugin"
        self.make_package()
        self.opts = dict(
            package_sha256=reg._digest(self.package),
            runtime_root=self.base,
            managed_python=self.base / "python.exe",
            approved=True,
            node_stopped=True,
            license_ack=m.ACK,
        )
        self.addCleanup(patch.stopall)
        patch.object(life, "_read", return_value={"owners": [reg.PLUGIN]}).start()
        patch.object(life, "_active", return_value=True).start()
        patch.object(life, "_verify", return_value=None).start()

    def make_package(self, extra=None):
        with zipfile.ZipFile(self.package, "w") as z:
            z.writestr(reg.PLUGIN + "/plugin.json", json.dumps(self.manifest))
            z.writestr(reg.PLUGIN + "/plugin.py", "# fixture")
            z.writestr(reg.PLUGIN + "/mediahub_voice_core/__init__.py", "")
            if extra:
                z.writestr(extra, "bad")

    def test_register_and_tamper(self):
        self.assertTrue(reg.register_candidate(self.inst, self.package, **self.opts)["registered"])
        target = self.inst.plugin_root / reg.PLUGIN
        reg.verify_registration(target)
        with self.assertRaises(ValueError):
            reg.register_candidate(self.inst, self.package, **self.opts)
        (target / "plugin.py").write_text("changed")
        with self.assertRaises(ValueError):
            reg.verify_registration(target)

    def test_private_unregistration(self):
        reg.register_candidate(self.inst, self.package, **self.opts)
        with self.assertRaises(PluginInstallError):
            self.inst.uninstall(reg.PLUGIN)
        with self.assertRaises(ValueError):
            reg.unregister_candidate(
                self.inst, runtime_root=self.base, approved=True, node_stopped=True
            )
        with patch.object(life, "_active", return_value=False):
            result = reg.unregister_candidate(
                self.inst, runtime_root=self.base, approved=True, node_stopped=True
            )
        self.assertTrue(result["runtime_retained"])
        self.assertFalse((self.inst.plugin_root / reg.PLUGIN).exists())

    def test_approval_and_hash(self):
        for key, value in [
            ("approved", False),
            ("node_stopped", False),
            ("license_ack", None),
            ("package_sha256", "0" * 64),
        ]:
            with self.assertRaises(ValueError):
                reg.register_candidate(self.inst, self.package, **dict(self.opts, **{key: value}))
        self.assertFalse((self.inst.plugin_root / reg.PLUGIN).exists())

    def test_public_still_blocked(self):
        with self.assertRaisesRegex(
            PluginInstallError, "Produktionsinstallation noch nicht freigegeben"
        ):
            self.inst.install(self.package)

    def test_legacy_and_dependency(self):
        p = self.base / "voice_reviewed_runtime"
        p.mkdir()
        with self.assertRaises(ValueError):
            reg.register_candidate(self.inst, self.package, **self.opts)
        p.rmdir()
        (self.inst.plugin_root / "mediahub.speech_to_text" / "plugin.json").unlink()
        with self.assertRaises((ValueError, OSError)):
            reg.register_candidate(self.inst, self.package, **self.opts)

    def test_unsafe_extra(self):
        self.make_package(reg.PLUGIN + "/evil.exe")
        with self.assertRaises(ValueError):
            reg.register_candidate(
                self.inst, self.package, **dict(self.opts, package_sha256=reg._digest(self.package))
            )
        self.assertFalse((self.inst.plugin_root / reg.PLUGIN).exists())


if __name__ == "__main__":
    unittest.main()
