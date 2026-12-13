"""Conservative, process-local admission for incremental GPU allocations.

Provider reports currently free MiB by stable device ID. Reservations are
pending allocation budgets, not a measurement of resident model memory.
Keep a lease until allocation/work completes; resident memory must then be
reflected in the provider. Only explicitly registered idle models may be evicted.
"""
from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from threading import RLock
from uuid import uuid4


class ResourceUnavailable(RuntimeError):
    """Requested GPU budget cannot safely be admitted."""


@dataclass(frozen=True)
class Reservation:
    token: str
    owner: str
    device_id: str
    mib: int


@dataclass(frozen=True)
class ResidentModel:
    owner: str
    device_id: str
    unload: Callable[[], bool]


class ResourceManager:
    def __init__(self, free_memory: Callable[[], Mapping[str, int]], *,
                 reserve_mib: int = 256) -> None:
        if type(reserve_mib) is not int or reserve_mib < 0:
            raise ValueError("Invalid safety margin")
        self._provider = free_memory
        self._margin = reserve_mib
        self._lock = RLock()
        self._leases: dict[str, Reservation] = {}
        self._models: dict[str, ResidentModel] = {}
        self._active: dict[str, int] = {}
        self._evicting: set[str] = set()

    @contextmanager
    def model_use(self, owner: str) -> Iterator[None]:
        """All model access, including loading, must hold this guard."""
        with self._lock:
            if owner in self._evicting:
                raise ResourceUnavailable("Model eviction in progress")
            self._active[owner] = self._active.get(owner, 0) + 1
        try:
            yield
        finally:
            with self._lock:
                self._active[owner] -= 1
                if not self._active[owner]:
                    del self._active[owner]

    def register_model(self, owner: str, device_id: str,
                       unload: Callable[[], bool]) -> None:
        if not owner or not device_id or not callable(unload):
            raise ValueError("Invalid resident model")
        with self._lock:
            if not self._active.get(owner) or owner in self._evicting:
                raise RuntimeError("Registration requires model_use guard")
            self._models[owner] = ResidentModel(owner, device_id, unload)

    def unregister_model(self, owner: str) -> None:
        with self._lock:
            if owner in self._evicting or not self._active.get(owner):
                raise RuntimeError("Unregistration requires model_use guard")
            self._models.pop(owner, None)

    def _evict_one(self, device_id: str, attempted: set[str]) -> bool:
        # Called under the manager lock. Callback runs outside it; the
        # eviction marker prevents concurrent use of the selected model.
        for owner, model in self._models.items():
            if (model.device_id == device_id and owner not in attempted
                    and owner not in self._active and owner not in self._evicting):
                attempted.add(owner)
                self._evicting.add(owner)
                break
        else:
            return False
        self._lock.release()
        try:
            try:
                success = model.unload() is True
            except Exception:
                success = False
        finally:
            self._lock.acquire()
            self._evicting.remove(owner)
        if success:
            self._models.pop(owner, None)
        return True


    def acquire(self, owner: str, device_id: str, mib: int) -> Reservation:
        if not owner or not device_id or type(mib) is not int or mib <= 0:
            raise ValueError("Invalid resource request")
        with self._lock:
            attempted: set[str] = set()
            while True:
                try:
                    free = self._provider().get(device_id)
                except Exception as exc:
                    raise ResourceUnavailable("GPU telemetry unavailable") from exc
                if type(free) is not int or free < 0:
                    raise ResourceUnavailable("GPU telemetry unavailable")
                pending = sum(r.mib for r in self._leases.values()
                              if r.device_id == device_id)
                if mib <= free - pending - self._margin:
                    break
                if not self._evict_one(device_id, attempted):
                    raise ResourceUnavailable("Insufficient GPU memory budget")
            lease = Reservation(uuid4().hex, owner, device_id, mib)
            self._leases[lease.token] = lease
            return lease

    def release(self, lease: Reservation) -> bool:
        with self._lock:
            if self._leases.get(lease.token) != lease:
                return False
            del self._leases[lease.token]
            return True

    def reservations(self) -> tuple[Reservation, ...]:
        with self._lock:
            return tuple(self._leases.values())

    @contextmanager
    def reserve(self, owner: str, device_id: str, mib: int) -> Iterator[Reservation]:
        lease = self.acquire(owner, device_id, mib)
        try:
            yield lease
        finally:
            self.release(lease)
