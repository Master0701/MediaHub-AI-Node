import tempfile
import unittest

from windows_compute_node.hardware.resource_manager import ResourceManager
from windows_compute_node.jobs.queue import JobQueue
from windows_compute_node.workers.dispatcher import JobDispatcher
from windows_compute_node.workers.registry import WorkerRegistry


class DispatcherResourceTests(unittest.TestCase):
    def run_job(self, budget, handler, free=1024, manager=True):
        jobs, workers = JobQueue(), WorkerRegistry()
        self.manager = ResourceManager(lambda: {"gpu": free})
        workers.register(
            worker_id="w",
            name="w",
            job_types=["test"],
            handler=handler,
            metadata={} if budget is None else {"gpu_reservation": budget},
        )
        with tempfile.TemporaryDirectory() as directory:
            dispatcher = JobDispatcher(
                jobs=jobs,
                workers=workers,
                runtime_dir=directory,
                resource_manager=self.manager if manager else None,
            )
            job = jobs.create(job_type="test")
            result = dispatcher.execute(job["job_id"])
        self.assertFalse(self.manager.reservations())
        return result

    def test_legacy(self):
        self.assertEqual(self.run_job(None, lambda _: 42, manager=False)["status"], "completed")

    def test_reservation(self):
        def handler(_):
            self.assertEqual(self.manager.reservations()[0].mib, 500)
            return 42

        self.assertEqual(
            self.run_job({"device_id": "gpu", "mib": 500}, handler)["status"], "completed"
        )

    def test_denied(self):
        called = []
        result = self.run_job({"device_id": "gpu", "mib": 900}, lambda _: called.append(True))
        self.assertEqual(result["status"], "failed")
        self.assertFalse(called)

    def test_error(self):
        def handler(_):
            raise RuntimeError("test failure")

        self.assertEqual(
            self.run_job({"device_id": "gpu", "mib": 500}, handler)["status"], "failed"
        )

    def test_missing_manager(self):
        self.assertEqual(
            self.run_job({"device_id": "gpu", "mib": 500}, lambda _: 42, manager=False)["status"],
            "failed",
        )
