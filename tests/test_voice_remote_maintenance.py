import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from windows_compute_node.runtime_support import voice_remote_maintenance as maintenance


class MaintenanceRequestTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "runtime"
        self.root.mkdir()

    def arm(self, action="activate"):
        return maintenance.arm(self.root, action, approved=True)

    def request(self, plan):
        return {**{k: plan[k] for k in ("id", "action", "sha256")}, "confirmed": True}

    def test_default_disabled(self):
        self.assertEqual(maintenance.status(self.root)["state"], "disabled")
        self.assertFalse((self.root / maintenance.TICKET).exists())

    def test_requires_local_approval(self):
        with self.assertRaises(ValueError):
            maintenance.arm(self.root, "activate")
        with self.assertRaises(ValueError):
            maintenance.arm(self.root, "other", approved=True)

    def test_queue_and_replay(self):
        p = self.arm()
        req = self.request(p)
        self.assertEqual(maintenance.queue(self.root, req)["state"], "queued")
        with self.assertRaises(ValueError):
            maintenance.queue(self.root, req)
        self.assertEqual(maintenance.status(self.root)["state"], "queued")

    def test_cannot_change_action_or_hash(self):
        req = self.request(self.arm())
        for key, value in [
            ("action", "deactivate"),
            ("sha256", "0" * 64),
            ("id", "a" * 32),
            ("confirmed", False),
        ]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                maintenance.queue(self.root, {**req, key: value})
        self.assertEqual(maintenance.status(self.root)["state"], "armed")

    def test_no_arbitrary_paths(self):
        req = self.request(self.arm())
        with self.assertRaises(ValueError):
            maintenance.queue(self.root, {**req, "path": "C:/other"})

    def test_expiry(self):
        p = self.arm()
        with patch.object(maintenance.time, "time", return_value=p["expires"]):
            self.assertEqual(maintenance.status(self.root)["state"], "expired")
            with self.assertRaises(ValueError):
                maintenance.queue(self.root, self.request(p))

    def test_local_cancel_and_rearm(self):
        p = self.arm()
        maintenance.queue(self.root, self.request(p))
        with self.assertRaises(ValueError):
            maintenance.cancel(self.root)
        self.assertEqual(maintenance.cancel(self.root, approved=True)["state"], "cancelled")
        new = self.arm("deactivate")
        self.assertNotEqual(new["id"], p["id"])
        self.assertEqual(new["action"], "deactivate")

    def test_existing_request_not_overwritten(self):
        self.arm()
        with self.assertRaises(ValueError):
            self.arm("deactivate")

    def test_invalid_receipt_refused(self):
        self.arm()
        (self.root / maintenance.TICKET).write_text(json.dumps({"unknown": True}), encoding="utf-8")
        self.assertEqual(maintenance.status(self.root)["state"], "unavailable")
        with self.assertRaises(ValueError):
            self.arm()

    def test_local_apply_needs_approval(self):
        p = self.arm()
        maintenance.queue(self.root, self.request(p))
        with patch.object(maintenance, "_assert_stopped") as check:
            with self.assertRaises(ValueError):
                maintenance.apply(self.root, p["id"])
            check.assert_not_called()

    def test_running_node_refused(self):
        p = self.arm()
        maintenance.queue(self.root, self.request(p))
        with patch.object(maintenance, "_assert_stopped", side_effect=ValueError("running")):
            with self.assertRaisesRegex(ValueError, "running"):
                maintenance.apply(self.root, p["id"], approved=True)
        self.assertEqual(maintenance.status(self.root)["state"], "queued")

    def test_lock_refuses_concurrent_request(self):
        p = self.arm()
        with maintenance._lock(self.root):
            with self.assertRaises(FileExistsError):
                maintenance.queue(self.root, self.request(p))
        self.assertEqual(maintenance.status(self.root)["state"], "armed")

    def test_apply_roundtrip_with_existing_fixture(self):
        # Reuse the established tiny real installer fixture, not a new runtime.
        from test_voice_local_maintenance import MaintenanceTests

        fixture = MaintenanceTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        with (
            patch.object(maintenance, "CANDIDATE_SHA256", fixture.args["package_sha256"]),
            patch.object(maintenance, "_assert_stopped"),
        ):
            p = maintenance.arm(fixture.base, "activate", approved=True)
            maintenance.queue(fixture.base, self.request(p))
            result = maintenance.apply(
                fixture.base, p["id"], approved=True, candidate=fixture.package
            )
            self.assertEqual(result["request"]["state"], "completed")
            self.assertTrue(fixture.target.is_dir())
            with self.assertRaises(ValueError):
                maintenance.apply(fixture.base, p["id"], approved=True, candidate=fixture.package)
            p = maintenance.arm(fixture.base, "deactivate", approved=True)
            maintenance.queue(fixture.base, self.request(p))
            result = maintenance.apply(fixture.base, p["id"], approved=True)
            self.assertEqual(result["request"]["state"], "completed")
            self.assertFalse(fixture.target.exists())
            fixture.unchanged_stores()

    def test_apply_failure_does_not_report_success(self):
        from test_voice_local_maintenance import MaintenanceTests

        fixture = MaintenanceTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        with (
            patch.object(maintenance, "CANDIDATE_SHA256", fixture.args["package_sha256"]),
            patch.object(maintenance, "_assert_stopped"),
            patch.object(
                type(fixture.inst),
                "activate_prepared_voice_dev",
                side_effect=ValueError("fixture failure"),
            ),
        ):
            p = maintenance.arm(fixture.base, "activate", approved=True)
            maintenance.queue(fixture.base, self.request(p))
            with self.assertRaisesRegex(ValueError, "fixture failure"):
                maintenance.apply(fixture.base, p["id"], approved=True, candidate=fixture.package)
            self.assertEqual(maintenance.status(fixture.base)["state"], "failed")
            self.assertFalse(fixture.target.exists())

    def handler(self, p, *, auth=True, host="127.0.0.1"):
        req = self.request(p)
        handler = Mock()
        handler.api = SimpleNamespace(
            runtime_dir=self.root, identity={"node_id": "fixture"}, token_store=Mock()
        )
        handler.api.token_store.validate.return_value = auth
        handler._require_auth.return_value = True
        handler.connection = object()
        handler.client_address = (host, 1234)
        handler.headers = {
            "Content-Length": str(len(json.dumps(req))),
            "Content-Type": "application/json",
        }
        handler._read_json.return_value = req
        return handler

    def test_http_request_and_no_install(self):
        from windows_compute_node.service import voice_tool_api

        p = self.arm()
        h = self.handler(p)
        voice_tool_api.handle_post(h, voice_tool_api.PREFIX + "maintenance")
        code, result = h._send_json.call_args.args
        self.assertEqual(code, 202)
        self.assertIs(result["executed"], False)
        self.assertEqual(result["maintenance_request"]["state"], "queued")

    def test_http_auth_even_if_general_auth_enabled_or_disabled(self):
        from windows_compute_node.service import voice_tool_api

        p = self.arm()
        h = self.handler(p, auth=False)
        voice_tool_api.handle_post(h, voice_tool_api.PREFIX + "maintenance")
        self.assertEqual(h._send_json.call_args.args[0], 401)
        h._require_auth.assert_not_called()
        h._read_json.assert_not_called()
        self.assertEqual(maintenance.status(self.root)["state"], "armed")

    def test_remote_plain_http_rejected(self):
        from windows_compute_node.service import voice_tool_api

        p = self.arm()
        h = self.handler(p, host="192.0.2.1")
        voice_tool_api.handle_post(h, voice_tool_api.PREFIX + "maintenance")
        self.assertEqual(h._send_json.call_args.args[0], 403)
        h._read_json.assert_not_called()

    def test_http_body_bound(self):
        from windows_compute_node.service import voice_tool_api

        p = self.arm()
        h = self.handler(p)
        h.headers["Content-Length"] = "2049"
        voice_tool_api.handle_post(h, voice_tool_api.PREFIX + "maintenance")
        self.assertEqual(h._send_json.call_args.args[0], 400)
        h._read_json.assert_not_called()


if __name__ == "__main__":
    unittest.main()
