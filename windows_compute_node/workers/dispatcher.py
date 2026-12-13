"""Job dispatcher for Compute-Node workers."""

from __future__ import annotations

from contextlib import nullcontext
from typing import Any

from windows_compute_node.hardware.resource_manager import ResourceUnavailable
from windows_compute_node.jobs.input_cleanup import (
    JobInputCleanup,
)
from windows_compute_node.jobs.queue import (
    JobQueue,
)
from windows_compute_node.workers.registry import (
    WorkerRegistry,
)


class JobDispatcher:
    def __init__(
        self,
        *,
        jobs: JobQueue,
        workers: WorkerRegistry,
        runtime_dir,
        activity=None,
        resource_manager=None,
    ) -> None:
        self.jobs = jobs
        self.workers = workers
        self.activity = activity
        self.resource_manager = resource_manager
        self.input_cleanup = JobInputCleanup(runtime_dir)

    def _cleanup_input(
        self,
        job_id: str,
    ) -> None:
        try:
            self.input_cleanup.cleanup_job(job_id)
        except OSError:
            # Cleanup-Probleme duerfen das eigentliche
            # Worker-Ergebnis nicht zerstoeren.
            pass

    def execute(
        self,
        job_id: str,
    ) -> dict[str, Any]:
        # Acquire lifecycle protection before looking up the worker. A reload
        # must not retire that worker while this request is in flight.
        if self.activity is None:
            return self._execute(job_id)
        self.activity.begin_job()
        try:
            return self._execute(job_id)
        finally:
            self.activity.end_job()

    def _execute(self, job_id: str) -> dict[str, Any]:
        job = self.jobs.get(job_id)

        if job is None:
            raise KeyError(job_id)

        if job["status"] == "cancelled":
            self._cleanup_input(job_id)
            return job

        if job["status"] != "queued":
            return job

        worker = self.workers.find_for_job(job["job_type"])

        if worker is None:
            failed_job = self.jobs.set_status(
                job_id,
                "failed",
                error=(
                    "Kein installierter, "
                    "aktivierter und gesunder "
                    "Worker fuer Jobtyp "
                    f"{job['job_type']} "
                    "verfuegbar."
                ),
            )

            self._cleanup_input(job_id)
            return failed_job

        handler = worker["handler"]

        self.jobs.set_status(
            job_id,
            "running",
        )

        try:
            request = {
                "job_id": job_id,
                "job_type": job["job_type"],
                "payload": job["payload"],
                "execution": job["execution"],
            }
            # Only trusted worker metadata opts into admission. The worker
            # must actually use the declared GPU and incremental budget.
            budget = worker.get("metadata", {}).get("gpu_reservation")
            lease = nullcontext()
            if budget is not None:
                if self.resource_manager is None:
                    raise ResourceUnavailable("Resource manager unavailable")
                lease = self.resource_manager.reserve(job_id, budget["device_id"], budget["mib"])
            with lease:
                result = handler(request)

        except Exception as exc:
            failed_job = self.jobs.set_status(
                job_id,
                "failed",
                error=(f"{type(exc).__name__}: {exc}"),
            )

            self._cleanup_input(job_id)
            return failed_job

        completed_job = self.jobs.set_status(
            job_id,
            "completed",
            result={
                "worker_id": worker["worker_id"],
                "output": result,
            },
        )

        self._cleanup_input(job_id)
        return completed_job
