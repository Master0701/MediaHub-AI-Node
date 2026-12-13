import subprocess
import unittest
from unittest.mock import patch

from windows_compute_node.hardware.gpu_telemetry import nvidia_free_memory, parse_memory
from windows_compute_node.hardware.resource_manager import ResourceManager, ResourceUnavailable


class TelemetryTests(unittest.TestCase):
    def test_multiple(self):
        self.assertEqual(
            parse_memory("GPU-a, 8192, 6681\nGPU-b, 4096, 1000"), {"GPU-a": 6681, "GPU-b": 1000}
        )

    def test_invalid(self):
        for row in (
            "GPU-a, 8192, N/A",
            "GPU-a, 1, 2",
            "GPU-a, 2, -1",
            "GPU-a, 0, 0",
            "bad, 2, 1",
            "GPU-a, 2",
            "GPU-a, 2, 1\nGPU-a, 2, 1",
        ):
            with self.subTest(row=row), self.assertRaises(ValueError):
                parse_memory(row)

    def test_empty(self):
        self.assertEqual(parse_memory(""), {})

    @patch("windows_compute_node.hardware.gpu_telemetry.shutil.which", return_value=None)
    def test_missing(self, which):
        with self.assertRaises(ResourceUnavailable):
            ResourceManager(nvidia_free_memory).acquire("job", "GPU-a", 1)

    @patch("windows_compute_node.hardware.gpu_telemetry.shutil.which", return_value="nvidia-smi")
    @patch("windows_compute_node.hardware.gpu_telemetry.subprocess.run")
    def test_live_and_timeout(self, run, which):
        run.return_value.stdout = "GPU-a, 8192, 6681"
        manager = ResourceManager(nvidia_free_memory)
        with manager.reserve("job", "GPU-a", 6425):
            pass
        self.assertEqual(run.call_args.kwargs["timeout"], 5)
        run.side_effect = subprocess.TimeoutExpired("nvidia-smi", 5)
        with self.assertRaises(ResourceUnavailable):
            manager.acquire("job", "GPU-a", 1)
