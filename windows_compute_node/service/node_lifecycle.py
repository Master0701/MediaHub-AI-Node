"""Windows-only lifecycle gate; do not change the shared Pi controller."""

from __future__ import annotations

from contextlib import contextmanager
from threading import Condition, get_ident

from shared.node_activity import NodeActivityController


class LifecycleUnavailable(RuntimeError):
    """The node cannot start new work during a lifecycle transition."""


class WindowsNodeActivityController(NodeActivityController):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._changed = Condition(self._lock)
        self._maintenance_owner = None
        self._closing = False
        self._invalid = False

    def _require_ready(self):
        if self._closing:
            raise LifecycleUnavailable("Node is shutting down")
        if self._maintenance_owner is not None:
            raise LifecycleUnavailable("Plugin maintenance in progress")
        if self._invalid:
            raise LifecycleUnavailable("Plugin reload required after lifecycle failure")

    def begin_job(self):
        # Atomic with respect to sleep, wake and maintenance admission.
        with self._lock:
            self._require_ready()
            super().begin_job()

    def try_begin_local_job(self):
        """Admit an already awake local job without blocking a lifecycle hook.

        Idle microphone capture is not a job. Sleep may stop it while holding
        the lifecycle lock, so the transition to inference must never wait.
        """
        if not self._lock.acquire(blocking=False):
            return False
        try:
            if (
                self._closing
                or self._maintenance_owner is not None
                or self._invalid
                or self._sleeping
                or self._waking
            ):
                return False
            self._active_jobs += 1
            self.note_mediahub_activity()
            return True
        finally:
            self._lock.release()

    def end_job(self):
        with self._changed:
            super().end_job()
            self._changed.notify_all()

    def wake(self):
        with self._lock:
            self._require_ready()
            try:
                super().wake()
            except Exception as exc:
                raise LifecycleUnavailable("Plugin wake failed: " + str(exc)) from exc

    def sleep(self):
        with self._lock:
            if self._closing or self._maintenance_owner is not None or self._invalid:
                return False
            result = super().sleep()
            if not result and self._last_error:
                # A partially failed sleep may already have stopped some plugins.
                # Require a full wake before admitting the next job.
                self._sleeping = True
            return result

    def check_idle(self):
        with self._lock:
            return super().check_idle()

    @contextmanager
    def maintenance(self):
        """Exclusive maintenance, fail fast rather than interrupt a job.

        Nested install/reload calls on the same thread share the gate. The
        mutex is not held while stopping the web bridge or doing installer I/O.
        """
        owner = get_ident()
        with self._changed:
            nested = self._maintenance_owner == owner
            if not nested:
                if self._closing or self._maintenance_owner is not None or self._active_jobs:
                    raise LifecycleUnavailable("Node busy; retry plugin maintenance later")
                self._maintenance_owner = owner
        try:
            yield
        finally:
            if not nested:
                with self._changed:
                    self._maintenance_owner = None
                    self.note_mediahub_activity()
                    self._changed.notify_all()

    def mark_reload_failed(self):
        with self._lock:
            self._invalid = True
            self._last_error = "Plugin reload failed; successful reload required"

    def mark_reloaded(self):
        with self._lock:
            self._invalid = False
            self._sleeping = True
            self._last_error = ""

    def close_and_drain(self):
        """Reject new work and wait for admitted work/maintenance to finish."""
        with self._changed:
            self._closing = True
            self._changed.wait_for(
                lambda: not self._active_jobs and self._maintenance_owner is None
            )

    def status(self):
        with self._lock:
            status = super().status()
            # Keep the existing status schema and state values for clients.
            status["maintenance"] = self._maintenance_owner is not None
            status["closing"] = self._closing
            status["reload_required"] = self._invalid
            return status
