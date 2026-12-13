import hashlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from windows_compute_node.runtime_support import voice_remote_maintenance as tickets
from windows_compute_node.runtime_support import voice_restart_maintenance as auto


class RestartTests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.package = self.root / "candidate.mhaiplugin"
        self.package.write_bytes(b"fixture")
        p = patch.object(tickets, "CANDIDATE_SHA256", hashlib.sha256(b"fixture").hexdigest())
        p.start()
        self.addCleanup(p.stop)

    def arm(self, action="activate"):
        return auto.arm(
            self.root,
            action,
            approved=True,
            candidate=self.package if action == "activate" else None,
        )

    def queue(self, p):
        return tickets.queue(
            self.root, {**{k: p[k] for k in ("id", "action", "sha256")}, "confirmed": True}
        )

    def test_default_and_manual(self):
        self.assertFalse(auto.status(self.root)["auto_restart_approved"])
        self.queue(tickets.arm(self.root, "deactivate", approved=True))
        with patch.object(tickets, "_apply") as execute:
            self.assertIsNone(auto.apply_at_startup(self.root))
            execute.assert_not_called()

    def test_approval_and_hash(self):
        with self.assertRaises(ValueError):
            auto.arm(self.root, "activate", candidate=self.package)
        self.package.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            self.arm()
        self.assertEqual(tickets.status(self.root)["state"], "disabled")

    def test_no_path_exposure_and_no_remote_path(self):
        p = self.arm()
        self.assertNotIn("candidate", p)
        self.assertNotIn(str(self.package), json.dumps(p))
        with self.assertRaises(ValueError):
            tickets.queue(
                self.root,
                {
                    **{k: p[k] for k in ("id", "action", "sha256")},
                    "confirmed": True,
                    "candidate": "other",
                },
            )

    def test_only_after_handoff(self):
        p = self.arm()
        self.queue(p)
        with patch.object(tickets, "_apply") as execute:
            self.assertIsNone(auto.apply_at_startup(self.root))
            execute.assert_not_called()
        auto.mark_handoff(self.root, p["id"])
        with (
            patch.object(auto, "_assert_startup_exclusive"),
            patch.object(tickets, "_apply", return_value={"ok": True}) as execute,
        ):
            self.assertEqual(auto.apply_at_startup(self.root), {"ok": True})
            execute.assert_called_once()
            self.assertEqual(execute.call_args.args[1], p["id"])
            self.assertEqual(execute.call_args.kwargs["candidate"], str(self.package))
            self.assertIsNone(auto.apply_at_startup(self.root))

    def test_other_node_refused_without_mutation(self):
        p = self.arm()
        self.queue(p)
        auto.mark_handoff(self.root, p["id"])
        with (
            patch.object(auto, "_assert_startup_exclusive", side_effect=RuntimeError("other node")),
            patch.object(tickets, "_apply") as execute,
        ):
            with self.assertRaisesRegex(RuntimeError, "other node"):
                auto.apply_at_startup(self.root)
            execute.assert_not_called()
        self.assertFalse(auto.status(self.root)["auto_restart_approved"])

    def test_expired_and_cancelled(self):
        p = self.arm()
        self.queue(p)
        with patch.object(tickets.time, "time", return_value=p["expires"]):
            self.assertFalse(auto.status(self.root)["auto_restart_approved"])
            with self.assertRaises(ValueError):
                auto.mark_handoff(self.root, p["id"])
        tickets.cancel(self.root, approved=True)
        self.assertFalse(auto.status(self.root)["auto_restart_approved"])
        q = tickets.arm(self.root, "deactivate", approved=True)
        self.assertNotEqual(p["id"], q["id"])
        self.assertFalse(auto.status(self.root)["auto_restart_approved"])

    def test_restart_once(self):
        p = self.arm()
        self.queue(p)
        restart = Mock()
        auto.watch(self.root, restart, threading.Event(), interval=0)
        restart.assert_called_once_with(p["id"])

    def test_failed_restart_revokes(self):
        p = self.arm()
        self.queue(p)
        with patch.object(auto.LOG, "exception"):
            auto.watch(
                self.root,
                Mock(side_effect=RuntimeError("drain failed")),
                threading.Event(),
                interval=0,
            )
        self.assertFalse(auto.status(self.root)["auto_restart_approved"])
        self.assertEqual(tickets.status(self.root)["state"], "queued")

    def test_process_inventory(self):
        exe = "C:/MediaHub/MediaHub-Compute-Node.exe"

        def row(pid, ppid, name="MediaHub-Compute-Node.exe", path=exe, cmd="node"):
            return dict(
                ProcessId=pid, ParentProcessId=ppid, Name=name, ExecutablePath=path, CommandLine=cmd
            )

        own = row(2, 1)
        boot = row(1, 0)
        old = row(3, 0)
        py = row(4, 0, "python.exe", "python.exe", "python -m windows_compute_node.main")
        self.assertEqual(auto._other_nodes([own, boot, old, py], 2, exe, True), [3, 4])
        self.assertEqual(auto._other_nodes([own, boot], 2, exe, False), [1])
        self.assertEqual(
            auto._other_nodes([own, {**boot, "CommandLine": "other"}], 2, exe, True), [1]
        )
        with self.assertRaises(ValueError):
            auto._other_nodes([], 2, exe, True)

    def test_actual_small_fixture_roundtrip(self):
        from test_voice_local_maintenance import MaintenanceTests

        f = MaintenanceTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        with (
            patch.object(tickets, "CANDIDATE_SHA256", f.args["package_sha256"]),
            patch.object(auto, "_assert_startup_exclusive"),
        ):
            p = auto.arm(f.base, "activate", approved=True, candidate=f.package)
            tickets.queue(
                f.base, {**{k: p[k] for k in ("id", "action", "sha256")}, "confirmed": True}
            )
            auto.mark_handoff(f.base, p["id"])
            self.assertEqual(auto.apply_at_startup(f.base)["request"]["state"], "completed")
            self.assertTrue(f.target.is_dir())
            p = auto.arm(f.base, "deactivate", approved=True)
            tickets.queue(
                f.base, {**{k: p[k] for k in ("id", "action", "sha256")}, "confirmed": True}
            )
            auto.mark_handoff(f.base, p["id"])
            self.assertEqual(auto.apply_at_startup(f.base)["request"]["state"], "completed")
            self.assertFalse(f.target.exists())
            f.unchanged_stores()

    @unittest.skipUnless(os.name == "nt", "Windows mutex test")
    def test_windows_mutex_cross_process(self):
        code = (
            'import sys;from windows_compute_node.runtime_support.voice_restart_maintenan'
            'ce import runtime_lease\n'
            "with runtime_lease(sys.argv[1],0): pass"
        )
        with auto.runtime_lease(self.root, 0):
            child = subprocess.run(
                [sys.executable, "-B", "-c", code, str(self.root)], capture_output=True, timeout=30
            )
            self.assertNotEqual(child.returncode, 0)
        child = subprocess.run(
            [sys.executable, "-B", "-c", code, str(self.root)], capture_output=True, timeout=30
        )
        self.assertEqual(child.returncode, 0, child.stderr.decode(errors="replace"))

    @unittest.skipUnless(os.name == "nt", "Windows CIM inventory test")
    def test_windows_process_inventory(self):
        rows = auto._process_rows()
        self.assertEqual(len([r for r in rows if r.get("ProcessId") == os.getpid()]), 1)


if __name__ == "__main__":
    unittest.main()
