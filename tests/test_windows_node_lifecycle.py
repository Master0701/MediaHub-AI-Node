"""Deterministic Windows lifecycle and dispatcher integration tests."""

import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from windows_compute_node.plugins.installer import PluginInstallError
from windows_compute_node.service.api_server import ComputeNodeAPI, RequestHandler
from windows_compute_node.service.node_lifecycle import (
    LifecycleUnavailable,
    WindowsNodeActivityController,
)


class ThreadFixture(unittest.TestCase):
    def setUp(self):
        self.threads = []
        self.releases = []
        self.errors = []

    def latch(self):
        event = threading.Event()
        self.releases.append(event)
        return event

    def spawn(self, action):
        def run():
            try:
                action()
            except BaseException as exc:
                self.errors.append(exc)

        thread = threading.Thread(target=run, daemon=True)
        self.threads.append(thread)
        thread.start()
        return thread

    def finish(self, thread):
        thread.join(5)
        self.assertFalse(thread.is_alive(), "Worker did not finish")
        self.assertFalse(self.errors, repr(self.errors))

    def tearDown(self):
        for event in self.releases:
            event.set()
        for thread in self.threads:
            thread.join(5)
        self.assertFalse(any(t.is_alive() for t in self.threads))
        self.assertFalse(self.errors, repr(self.errors))

    def wait(self, event):
        self.assertTrue(event.wait(5), "Timed out waiting for test event")


class ThreadTests(ThreadFixture):
    def test_simultaneous_wake_is_completed_before_jobs(self):
        started, release = threading.Event(), self.latch()
        entered, second_attempt = threading.Event(), threading.Event()
        callbacks = []

        def wake():
            callbacks.append(True)
            started.set()
            self.wait(release)

        activity = WindowsNodeActivityController(wake_callback=wake)

        def job():
            activity.begin_job()
            try:
                self.assertTrue(release.is_set())
                entered.set()
            finally:
                activity.end_job()

        first = self.spawn(job)
        self.wait(started)

        def second_job():
            second_attempt.set()
            job()

        second = self.spawn(second_job)
        self.wait(second_attempt)
        self.assertFalse(entered.wait(0.05))
        release.set()
        self.finish(first)
        self.finish(second)
        self.assertEqual(callbacks, [True])
        self.assertEqual(activity.status()["active_jobs"], 0)

    def test_sleep_finishes_before_new_job(self):
        sleeping, release = threading.Event(), self.latch()
        entered, attempt = threading.Event(), threading.Event()
        wake = Mock()

        def sleep():
            sleeping.set()
            self.wait(release)

        activity = WindowsNodeActivityController(sleep_callback=sleep, wake_callback=wake)
        activity.wake()
        first = self.spawn(lambda: self.assertTrue(activity.sleep()))
        self.wait(sleeping)

        def job():
            attempt.set()
            activity.begin_job()
            try:
                self.assertEqual(wake.call_count, 2)
                entered.set()
            finally:
                activity.end_job()

        second = self.spawn(job)
        self.wait(attempt)
        self.assertFalse(entered.wait(0.05))
        release.set()
        self.finish(first)
        self.finish(second)
        self.assertEqual(activity.status()["active_jobs"], 0)

    def test_active_job_prevents_sleep_and_idle(self):
        sleep = Mock()
        activity = WindowsNodeActivityController(sleep_callback=sleep)
        activity.begin_job()
        try:
            self.assertFalse(activity.sleep())
            self.assertFalse(activity.check_idle())
            sleep.assert_not_called()
            with self.assertRaises(LifecycleUnavailable):
                with activity.maintenance():
                    self.fail("maintenance entered")
        finally:
            activity.end_job()
        self.assertTrue(activity.sleep())
        sleep.assert_called_once()

    def test_shutdown_drains_and_rejects_new_jobs(self):
        activity = WindowsNodeActivityController()
        activity.begin_job()
        closed = threading.Event()

        def close():
            activity.close_and_drain()
            closed.set()

        thread = self.spawn(close)
        try:
            deadline = time.monotonic() + 5
            while not activity.status()["closing"] and time.monotonic() < deadline:
                time.sleep(0.005)
            self.assertTrue(activity.status()["closing"])
            self.assertFalse(closed.is_set())
            with self.assertRaises(LifecycleUnavailable):
                activity.begin_job()
        finally:
            activity.end_job()
        self.finish(thread)
        self.assertTrue(closed.is_set())

    def test_maintenance_nested_and_other_threads_rejected(self):
        activity = WindowsNodeActivityController()
        with activity.maintenance():
            with activity.maintenance():

                def probe():
                    with self.assertRaises(LifecycleUnavailable):
                        activity.begin_job()
                    with self.assertRaises(LifecycleUnavailable):
                        with activity.maintenance():
                            self.fail("second maintenance entered")

                self.finish(self.spawn(probe))
                self.assertFalse(activity.sleep())
        self.assertFalse(activity.status()["maintenance"])
        activity.begin_job()
        activity.end_job()

    def test_wake_error_no_job_count(self):
        activity = WindowsNodeActivityController(
            wake_callback=Mock(side_effect=RuntimeError("wake error"))
        )
        with self.assertRaises(LifecycleUnavailable):
            activity.begin_job()
        self.assertEqual(activity.status()["active_jobs"], 0)
        self.assertEqual(activity.status()["state"], "error")
        activity.wake_callback = Mock()
        activity.begin_job()
        activity.end_job()
        self.assertEqual(activity.status()["state"], "ready")

    def test_partial_sleep_error_requires_wake(self):
        wake = Mock()
        activity = WindowsNodeActivityController(
            sleep_callback=Mock(side_effect=RuntimeError("sleep error")), wake_callback=wake
        )
        activity.wake()
        self.assertFalse(activity.sleep())
        self.assertEqual(activity.status()["state"], "error")
        activity.begin_job()
        activity.end_job()
        self.assertEqual(wake.call_count, 2)


class APIIntegrationTests(ThreadFixture):
    def setUp(self):
        super().setUp()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.api = ComputeNodeAPI(Path(self.tmp.name))
        self.api.interaktions_ki_web = Mock()

    def register(self, handler):
        self.api.workers.register(
            worker_id="probe", name="probe", job_types=["probe"], handler=handler
        )
        return self.api.jobs.create(job_type="probe")["job_id"]

    def test_reload_and_uninstall_refused_during_active_worker(self):
        started, release = threading.Event(), self.latch()

        def handler(_):
            started.set()
            self.wait(release)
            return 42

        job = self.register(handler)
        results = []
        thread = self.spawn(lambda: results.append(self.api.dispatcher.execute(job)))
        self.wait(started)
        with patch.object(self.api.plugin_installer, "uninstall") as uninstall:
            with self.assertRaises(PluginInstallError):
                self.api.uninstall_plugin("probe")
            uninstall.assert_not_called()
        with self.assertRaises(PluginInstallError):
            self.api.reload_plugins()
        self.api.interaktions_ki_web.stop.assert_not_called()
        release.set()
        self.finish(thread)
        self.assertEqual(results[0]["status"], "completed")
        manager, dispatcher, registry = (
            self.api.resource_manager,
            self.api.dispatcher,
            self.api.workers,
        )
        self.api.reload_plugins()
        self.assertIs(manager, self.api.resource_manager)
        self.assertIs(dispatcher, self.api.dispatcher)
        self.assertIsNot(registry, self.api.workers)
        self.assertIs(dispatcher.workers, self.api.workers)
        self.assertIs(self.api.plugin_loader.resource_manager, manager)
        self.assertEqual(self.api.activity.status()["active_jobs"], 0)
        new_job = self.register(lambda _: "new")
        self.assertEqual(dispatcher.execute(new_job)["result"]["output"], "new")

    def test_reload_gate_blocks_dispatch_and_preserves_queued_job(self):
        job = self.register(Mock())
        started, release = threading.Event(), self.latch()

        def stop():
            started.set()
            self.wait(release)

        self.api.interaktions_ki_web.stop.side_effect = stop
        thread = self.spawn(self.api.reload_plugins)
        self.wait(started)
        with self.assertRaises(LifecycleUnavailable):
            self.api.dispatcher.execute(job)
        self.assertEqual(self.api.jobs.get(job)["status"], "queued")
        release.set()
        self.finish(thread)
        self.api.workers.register(
            worker_id="new", name="new", job_types=["probe"], handler=lambda _: 17
        )
        self.assertEqual(self.api.dispatcher.execute(job)["result"]["output"], 17)

    def test_failed_reload_blocks_jobs_until_recovery(self):
        job = self.register(Mock())
        with patch.object(
            self.api.plugin_loader, "shutdown_all", return_value={"probe": "failure"}
        ):
            with self.assertRaises(PluginInstallError):
                self.api.reload_plugins()
        self.assertTrue(self.api.activity.status()["reload_required"])
        with self.assertRaises(LifecycleUnavailable):
            self.api.dispatcher.execute(job)
        self.assertEqual(self.api.jobs.get(job)["status"], "queued")
        self.api.reload_plugins()
        self.assertFalse(self.api.activity.status()["reload_required"])

    def test_dispatcher_failure_balances_activity(self):
        job = self.register(Mock(side_effect=ValueError("probe failed")))
        self.assertEqual(self.api.dispatcher.execute(job)["status"], "failed")
        self.assertEqual(self.api.activity.status()["active_jobs"], 0)
        self.assertTrue(self.api.activity.sleep())

    def test_sleep_errors_returned_by_loader_are_not_ignored(self):
        self.api.activity.wake()
        with patch.object(self.api.plugin_loader, "sleep_all", return_value={"probe": "failed"}):
            self.assertFalse(self.api.activity.sleep())
        self.assertEqual(self.api.activity.status()["state"], "error")
        self.api.activity.wake()
        self.assertEqual(self.api.activity.status()["state"], "ready")

    def test_shutdown_waits_for_dispatcher_and_then_unloads(self):
        started, release = threading.Event(), self.latch()

        def handler(_):
            started.set()
            self.wait(release)
            return "finished"

        job = self.register(handler)
        results = []
        thread = self.spawn(lambda: results.append(self.api.dispatcher.execute(job)))
        self.wait(started)
        with patch.object(self.api.plugin_loader, "shutdown_all", return_value={}) as shutdown:
            stop_thread = self.spawn(self.api.shutdown_plugins)
            try:
                deadline = time.monotonic() + 5
                while not self.api.activity.status()["closing"] and time.monotonic() < deadline:
                    time.sleep(0.005)
                self.assertTrue(self.api.activity.status()["closing"])
                shutdown.assert_not_called()
                new_job = self.api.jobs.create(job_type="probe")["job_id"]
                with self.assertRaises(LifecycleUnavailable):
                    self.api.dispatcher.execute(new_job)
            finally:
                release.set()
            self.finish(thread)
            self.finish(stop_thread)
            shutdown.assert_called_once()
        self.assertEqual(results[0]["status"], "completed")

    def test_confirmation_does_not_consume_plan_during_active_job(self):
        self.api._install_plans["probe"] = {"sha256": "hash"}
        self.api.activity.begin_job()
        try:
            with self.assertRaises(PluginInstallError):
                self.api.confirm_install_plan("probe", "hash")
            self.assertIn("probe", self.api._install_plans)
        finally:
            self.api.activity.end_job()

    def test_http_busy_returns_503_without_consuming_job(self):
        job = self.register(Mock())
        handler = RequestHandler.__new__(RequestHandler)
        handler.api = self.api
        handler.path = f"/jobs/{job}/execute"
        handler._require_auth = Mock(return_value=True)
        handler._send_json = Mock()
        with self.api.activity.maintenance():
            handler.do_POST()
            self.assertEqual(handler._send_json.call_args.args[0], 503)
            self.assertEqual(handler._send_json.call_args.args[1]["error"], "node_busy")
            self.assertEqual(self.api.jobs.get(job)["status"], "queued")
            handler.path = "/activity/heartbeat"
            handler.do_POST()
            self.assertEqual(handler._send_json.call_args.args[0], 503)
        self.assertEqual(self.api.activity.status()["active_jobs"], 0)

    def test_shutdown_waits_for_nested_maintenance(self):
        started, release = threading.Event(), self.latch()
        finished = threading.Event()

        def maintenance():
            with self.api.activity.maintenance():
                started.set()
                self.wait(release)
                with self.api.activity.maintenance():
                    finished.set()

        thread = self.spawn(maintenance)
        self.wait(started)
        with patch.object(self.api.plugin_loader, "shutdown_all", return_value={}) as shutdown:
            closing = self.spawn(self.api.shutdown_plugins)
            try:
                deadline = time.monotonic() + 5
                while not self.api.activity.status()["closing"] and time.monotonic() < deadline:
                    time.sleep(0.005)
                self.assertTrue(self.api.activity.status()["closing"])
                shutdown.assert_not_called()
            finally:
                release.set()
            self.finish(thread)
            self.finish(closing)
            shutdown.assert_called_once()
        self.assertTrue(finished.is_set())
