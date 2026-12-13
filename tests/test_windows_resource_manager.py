import unittest
from concurrent.futures import ThreadPoolExecutor

from windows_compute_node.hardware.resource_manager import ResourceManager, ResourceUnavailable


class ResourceTests(unittest.TestCase):
    def setUp(self):
        self.free = {"gpu-a": 1024, "gpu-b": 2048}
        self.manager = ResourceManager(lambda: self.free, reserve_mib=256)

    def test_budget(self):
        lease = self.manager.acquire("a", "gpu-a", 768)
        with self.assertRaises(ResourceUnavailable):
            self.manager.acquire("b", "gpu-a", 1)
        self.assertTrue(self.manager.release(lease))
        self.assertFalse(self.manager.release(lease))

    def test_devices(self):
        with self.manager.reserve("a", "gpu-a", 768):
            with self.manager.reserve("b", "gpu-b", 1792):
                self.assertEqual(len(self.manager.reservations()), 2)
        self.assertFalse(self.manager.reservations())

    def test_exception_cleanup(self):
        with self.assertRaisesRegex(RuntimeError, "work failed"):
            with self.manager.reserve("a", "gpu-a", 500):
                raise RuntimeError("work failed")
        self.assertFalse(self.manager.reservations())

    def test_missing_telemetry(self):
        for value in (None, -1, True, "1024"):
            self.free["gpu-a"] = value
            with self.assertRaises(ResourceUnavailable):
                self.manager.acquire("a", "gpu-a", 1)
        with self.assertRaises(ResourceUnavailable):
            self.manager.acquire("a", "missing", 1)

    def test_concurrent(self):
        def attempt(i):
            try:
                return self.manager.acquire(str(i), "gpu-a", 256)
            except ResourceUnavailable:
                return None

        with ThreadPoolExecutor(max_workers=8) as pool:
            leases = list(pool.map(attempt, range(16)))
        self.assertEqual(sum(x is not None for x in leases), 3)

    def test_fresh_measurement(self):
        self.free["gpu-a"] = 300
        with self.assertRaises(ResourceUnavailable):
            self.manager.acquire("a", "gpu-a", 45)

    def test_invalid_request(self):
        for amount in (0, -1, True, 1.5):
            with self.assertRaises(ValueError):
                self.manager.acquire("a", "gpu-a", amount)

    def test_provider_failure(self):
        def fail():
            raise OSError("unavailable")

        with self.assertRaises(ResourceUnavailable):
            ResourceManager(fail).acquire("a", "gpu-a", 1)


if __name__ == "__main__":
    unittest.main()
