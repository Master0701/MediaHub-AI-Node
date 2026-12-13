import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from windows_compute_node.runtime_support import voice_runtime as v


class CudaPins(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.base = Path(t.name)
        self.data = b"wheel"
        self.w = {
            "name": "onnxruntime-gpu",
            "version": "1",
            "filename": "gpu.whl",
            "bytes": len(self.data),
            "sha256": hashlib.sha256(self.data).hexdigest(),
        }
        p = self.base / "gpu.whl"
        p.write_bytes(self.data)
        self.inputs = {"gpu.whl": p}

    def test_exact_pins(self):
        self.assertEqual(len(v.CUDA_WHEELS), 7)
        self.assertIn("nvidia-nvjitlink-cu12", {x["name"] for x in v.CUDA_WHEELS})
        self.assertNotIn("onnxruntime", {x["name"] for x in v.cuda_spec()["wheels"]})
        self.assertEqual(len(v.cuda_spec()["wheels"]), 20)

    def test_no_cuda(self):
        self.assertFalse(v._cuda_inputs(None, None))
        with self.assertRaises(ValueError):
            v._cuda_inputs(None, v.CUDA_ACK)

    def test_ack_and_set(self):
        with patch.object(v, "CUDA_WHEELS", [self.w]):
            with self.assertRaises(ValueError):
                v._cuda_inputs(self.inputs, None)
            with self.assertRaises(ValueError):
                v._cuda_inputs({}, v.CUDA_ACK)
            self.assertTrue(v._cuda_inputs(self.inputs, v.CUDA_ACK))

    def test_hash_refused(self):
        with patch.object(v, "CUDA_WHEELS", [self.w]):
            self.inputs["gpu.whl"].write_bytes(b"wrong")
            with self.assertRaisesRegex(ValueError, "hash mismatch"):
                v._cuda_inputs(self.inputs, v.CUDA_ACK)

    def test_stage_rehash(self):
        with patch.object(v, "cuda_spec", return_value={"wheels": [self.w]}):
            v._stage_cuda(self.base, self.inputs, self.base / "out")
            self.assertEqual((self.base / "out/gpu.whl").read_bytes(), self.data)
            self.inputs["gpu.whl"].write_bytes(b"wrong")
            with self.assertRaisesRegex(ValueError, "mismatch"):
                v._stage_cuda(self.base, self.inputs, self.base / "bad")

    def test_receipt_not_approval(self):
        receipt = v._cuda_receipt(self.base / "python.exe")
        self.assertFalse(receipt["redistribution_approved"])
        self.assertEqual(len(receipt["wheels"]), 20)

    def test_invalid_receipt(self):
        (self.base / "cuda_runtime_receipt.json").write_text("{}")
        with self.assertRaisesRegex(ValueError, "receipt"):
            v.verify_cuda(self.base, self.base / "python.exe")

    def test_health_only_exact_metadata_warning(self):
        root = self.base / "piper"
        venv = root / "venv_cuda"
        (venv / "Scripts").mkdir(parents=True)
        (venv / "Scripts/python.exe").write_bytes(b"")
        (venv / "pyvenv.cfg").write_text(
            "home = " + str(self.base) + "\ninclude-system-site-packages = false\n"
        )
        good = (
            'Voice runtime command failed (1): piper-tts 1.9.0 requires onnxruntime, which is'
            ' not installed.'
        )
        with patch.object(v, "_run", side_effect=["{}", RuntimeError(good)]):
            self.assertIn(
                "pip_metadata_exception",
                v._health("piper_cuda", root, self.base / "python.exe", v.cuda_spec())["health"],
            )
        with patch.object(v, "_run", side_effect=["{}", RuntimeError(good + "\nother failure")]):
            with self.assertRaises(RuntimeError):
                v._health("piper_cuda", root, self.base / "python.exe", v.cuda_spec())


if __name__ == "__main__":
    unittest.main()
