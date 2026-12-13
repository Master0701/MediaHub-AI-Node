import unittest

from windows_compute_node.hardware.resource_manager import ResourceManager, ResourceUnavailable


class EvictionTests(unittest.TestCase):
    def setUp(self):
        self.free = {"a": 300, "b": 300}
        self.manager = ResourceManager(lambda: self.free)
        self.calls = 0

    def register(self, callback=None, device="a"):
        def unload():
            self.calls += 1
            self.free[device] = 1000
            return True

        with self.manager.model_use("model"):
            self.manager.register_model("model", device, callback or unload)

    def test_idle(self):
        self.register()
        with self.manager.reserve("job", "a", 500):
            self.assertEqual(self.calls, 1)

    def test_active(self):
        self.register()
        with self.manager.model_use("model"):
            with self.assertRaises(ResourceUnavailable):
                self.manager.acquire("job", "a", 500)
        self.assertEqual(self.calls, 0)

    def test_other_device(self):
        self.register(device="b")
        with self.assertRaises(ResourceUnavailable):
            self.manager.acquire("job", "a", 500)
        self.assertEqual(self.calls, 0)

    def test_remeasure(self):
        self.register(lambda: True)
        with self.assertRaises(ResourceUnavailable):
            self.manager.acquire("job", "a", 500)

    def test_failure(self):
        def fail():
            raise RuntimeError("failed")

        self.register(fail)
        with self.assertRaises(ResourceUnavailable):
            self.manager.acquire("job", "a", 500)
        with self.manager.model_use("model"):
            self.manager.unregister_model("model")

    def test_no_pressure(self):
        self.register()
        with self.manager.reserve("job", "a", 20):
            self.assertEqual(self.calls, 0)

    def test_guard_during_eviction(self):
        def unload():
            with self.assertRaises(ResourceUnavailable):
                with self.manager.model_use("model"):
                    self.fail("guard bypassed")
            self.free["a"] = 1000
            return True

        self.register(unload)
        with self.manager.reserve("job", "a", 500):
            pass
