import hashlib
import json
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from unittest.mock import Mock, patch

from windows_compute_node.runtime_support import voice_release_assets as assets
from windows_compute_node.runtime_support import voice_release_registration as reg
from windows_compute_node.runtime_support import voice_release_restart as regular
from windows_compute_node.runtime_support import voice_remote_maintenance as private
from windows_compute_node.runtime_support import voice_restart_maintenance as old


class RegularRestartTests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.pkg = self.root / "Voice.mhaiplugin"
        self.manifest = {
            "id": reg.PLUGIN,
            "name": "Voice Assistant",
            "version": reg.VERSION,
            "type": "worker",
            "entrypoint": "plugin:MediaHubVoiceAssistantPlugin",
            "api_version": "1",
            "description": "fixture",
            "author": "test",
            "license": "MIT",
            "enabled_by_default": False,
            "permissions": [],
            "capabilities": [],
            "job_types": [],
            "package_stage": "release",
            "targets": ["windows_compute"],
            "platforms": ["windows-amd64"],
            "required_tools": [],
            "dependencies": [
                {"id": k, "minimum_version": v, "targets": ["windows_compute"]}
                for k, v in reg.DEPENDENCIES.items()
            ],
            "runtime": {
                "isolated": True,
                "installation_managed": True,
                "dependencies": [],
                "models_bundled": False,
            },
        }
        with zipfile.ZipFile(self.pkg, "w") as z:
            for name in reg.REQUIRED_FILES:
                z.writestr(
                    reg.PLUGIN + "/" + name,
                    json.dumps(self.manifest) if name == "plugin.json" else "# fixture\n",
                )
        self.digest = hashlib.sha256(self.pkg.read_bytes()).hexdigest()
        self.request = "a" * 32
        self.target = self.root / "plugins" / reg.PLUGIN
        for k, v in reg.DEPENDENCIES.items():
            p = self.root / "plugins" / k
            p.mkdir(parents=True)
            (p / "plugin.json").write_text(json.dumps({"id": k, "version": v, "dependencies": []}))
        self.enterContext(patch.object(assets, "public_ready", return_value=True))
        self.enterContext(patch.object(old, "_assert_startup_exclusive"))
        self.prep = self.enterContext(
            patch.object(reg, "prepare_stopped_runtime", return_value={"ready": True})
        )
        self.enterContext(patch.object(reg, "require_prepared", return_value={"ready": True}))
        self.enterContext(patch.object(regular.LOG, "exception"))

    def stage(self, **kwargs):
        return regular.stage_install(
            self.root,
            self.pkg,
            self.digest,
            self.request,
            **{"license_ack": assets.RELEASE_ACK, **kwargs},
        )

    def handoff(self):
        self.stage()
        regular.arm_after_reply(self.root, self.request)
        regular.mark_handoff(self.root, self.request)

    def test_no_ack(self):
        with self.assertRaises(ValueError):
            self.stage(license_ack=None)
        self.assertEqual(regular.status(self.root)["state"], "idle")

    def test_public_gate(self):
        with (
            patch.object(assets, "public_ready", return_value=False),
            self.assertRaises(ValueError),
        ):
            self.stage()
        self.prep.assert_not_called()
        self.assertEqual(regular.status(self.root)["state"], "idle")

    def test_response_and_drain_required(self):
        self.stage()
        self.assertIsNone(regular.apply_at_startup(self.root))
        self.prep.assert_not_called()
        with self.assertRaises(ValueError):
            regular.mark_handoff(self.root, self.request)
        regular.arm_after_reply(self.root, self.request)
        self.assertIsNone(regular.apply_at_startup(self.root))
        self.prep.assert_not_called()
        regular.mark_handoff(self.root, self.request)
        self.assertEqual(regular.apply_at_startup(self.root)["state"], "completed")
        self.assertTrue(self.target.is_dir())
        self.prep.assert_called_once()
        self.assertIsNone(regular.apply_at_startup(self.root))
        self.prep.assert_called_once()
        self.assertFalse((self.root / ("voice-release-" + self.request + ".mhaiplugin")).exists())

    def test_install_remove_roundtrip(self):
        self.handoff()
        self.assertEqual(regular.apply_at_startup(self.root)["state"], "completed")
        self.assertTrue(self.target.is_dir())
        retained = self.root / "keep_runtime"
        retained.mkdir()
        (retained / "file").write_text("keep")
        id2 = "b" * 32
        regular.stage_remove(self.root, id2)
        regular.arm_after_reply(self.root, id2)
        regular.mark_handoff(self.root, id2)
        self.assertEqual(regular.apply_at_startup(self.root)["state"], "completed")
        self.assertFalse(self.target.exists())
        self.assertEqual((retained / "file").read_text(), "keep")

    def test_tampering(self):
        self.handoff()
        (self.root / ("voice-release-" + self.request + ".mhaiplugin")).write_bytes(b"changed")
        self.assertEqual(regular.apply_at_startup(self.root)["state"], "failed")
        self.prep.assert_not_called()
        self.assertFalse(self.target.exists())

    def test_restart_failure(self):
        self.stage()
        regular.arm_after_reply(self.root, self.request)
        e = threading.Event()

        def broken(id):
            e.set()
            raise RuntimeError("drain failure")

        regular.watch(self.root, broken, e, interval=0)
        self.assertEqual(regular.status(self.root)["state"], "failed")
        self.assertIsNone(regular.apply_at_startup(self.root))
        self.prep.assert_not_called()

    def test_response_failure(self):
        self.stage()
        regular.fail(self.root, self.request, "response_or_queue_failed")
        self.assertEqual(regular.status(self.root)["state"], "failed")
        with self.assertRaises(ValueError):
            regular.arm_after_reply(self.root, self.request)

    def test_other_node(self):
        self.handoff()
        with patch.object(old, "_assert_startup_exclusive", side_effect=RuntimeError("other node")):
            self.assertEqual(regular.apply_at_startup(self.root)["state"], "failed")
        self.prep.assert_not_called()

    def test_private_conflict(self):
        private.arm(self.root, "deactivate", approved=True)
        with self.assertRaises(ValueError):
            self.stage()
        self.assertEqual(private.status(self.root)["state"], "armed")

    def test_repeat_and_wrong_id(self):
        self.stage()
        with self.assertRaises(ValueError):
            self.stage()
        with self.assertRaises(ValueError):
            regular.arm_after_reply(self.root, "b" * 32)
        regular.arm_after_reply(self.root, self.request)
        with self.assertRaises(ValueError):
            regular.arm_after_reply(self.root, self.request)

    def test_expired(self):
        self.stage()
        regular.arm_after_reply(self.root, self.request)
        regular.mark_handoff(self.root, self.request)
        with patch.object(regular.time, "time", return_value=regular.status(self.root)["expires"]):
            self.assertEqual(regular.apply_at_startup(self.root)["state"], "expired")
        self.prep.assert_not_called()

    def test_cuda(self):
        self.stage(cuda=True)
        regular.arm_after_reply(self.root, self.request)
        regular.mark_handoff(self.root, self.request)
        self.assertEqual(regular.apply_at_startup(self.root)["state"], "completed")
        self.assertTrue(self.prep.call_args.kwargs["cuda"])

    def test_no_automatic_replay_after_failure(self):
        self.handoff()
        self.prep.side_effect = RuntimeError("install failed")
        self.assertEqual(regular.apply_at_startup(self.root)["state"], "failed")
        self.assertIsNone(regular.apply_at_startup(self.root))
        self.prep.assert_called_once()

    def test_watch_queued(self):
        self.stage()
        regular.arm_after_reply(self.root, self.request)
        callback = Mock()
        regular.watch(self.root, callback, threading.Event(), interval=0)
        callback.assert_called_once_with(self.request)

    def test_no_restart_if_other_private_approval_after_stage(self):
        self.stage()
        private.arm(self.root, "deactivate", approved=True)
        with self.assertRaises(ValueError):
            regular.arm_after_reply(self.root, self.request)

    def test_startup_idle_does_not_lock(self):
        (self.root / private.LOCK).write_text("stale")
        self.assertIsNone(regular.apply_at_startup(self.root))


if __name__ == "__main__":
    unittest.main()
