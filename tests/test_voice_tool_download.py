import hashlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from windows_compute_node.runtime_support import voice_tool_download as v


class VoiceToolDownloadTests(unittest.TestCase):
    def spec(self, data=b"abc"):
        return {
            "package_name": "fixture.zip",
            "package_bytes": len(data),
            "package_sha256": hashlib.sha256(data).hexdigest(),
            "planned_download_url": "https://github.com/Master0701/MediaHub_Tools/releases/download/mediahub-tools/fixture.zip",
        }

    def test_cpu_plan(self):
        self.assertEqual([x["id"] for x in v.plan()["packages"]], ["voice-piper", "voice-wake"])
        self.assertEqual(v.plan()["prerequisites"], ["python-runtime"])

    def test_cuda_opt_in(self):
        self.assertEqual(len(v.plan(cuda=True)["packages"]), 3)
        self.assertEqual(len(v.plan(wake=False)["packages"]), 1)

    def test_all_blocked_before_io(self):
        with patch.object(v, "_open") as op:
            for x in v.catalog():
                with self.assertRaises(v.VoiceToolError):
                    v.download(x["id"], "unused", confirmed=True)
            op.assert_not_called()

    def test_copy_cannot_change_policy(self):
        x = v.catalog()[0]
        x["allow_download"] = True
        self.assertFalse(v.catalog()[0]["allow_download"])

    def test_unknown(self):
        with self.assertRaises(v.VoiceToolError):
            v.download("unknown", "unused")

    def test_verified_transfer_and_cache(self):
        with tempfile.TemporaryDirectory() as root:
            p = v._transfer_verified(self.spec(), root, lambda url: io.BytesIO(b"abc"))
            self.assertEqual(p.read_bytes(), b"abc")
            self.assertEqual(
                v._transfer_verified(self.spec(), root, lambda url: self.fail("network")), p
            )
            self.assertEqual(list(Path(root).iterdir()), [p])

    def test_bad_transfers_cleaned(self):
        for data in (b"ab", b"abcd", b"xyz"):
            with tempfile.TemporaryDirectory() as root:
                with self.assertRaises(v.VoiceToolError):
                    v._transfer_verified(self.spec(), root, lambda url, data=data: io.BytesIO(data))
                self.assertEqual(list(Path(root).iterdir()), [])

    def test_existing_file_not_overwritten(self):
        with tempfile.TemporaryDirectory() as root:
            p = Path(root) / "fixture.zip"
            p.write_bytes(b"xyz")
            with self.assertRaises(v.VoiceToolError):
                v._transfer_verified(self.spec(), root, lambda url: self.fail("network"))
            self.assertEqual(p.read_bytes(), b"xyz")

    def test_bad_url_and_name(self):
        with tempfile.TemporaryDirectory() as root:
            for field, value in [
                ("planned_download_url", "https://example.com/fixture.zip"),
                ("package_name", "../fixture.zip"),
            ]:
                spec = self.spec()
                spec[field] = value
                with self.assertRaises(v.VoiceToolError):
                    v._transfer_verified(spec, root, lambda url: self.fail("network"))
            self.assertFalse(v._allowed_url("http://github.com/x"))
            self.assertFalse(v._allowed_url("https://github.com.example.com/x"))

    def test_local_missing(self):
        with tempfile.TemporaryDirectory() as root:
            self.assertFalse(v.local_candidate("voice-piper", root)["verified"])


if __name__ == "__main__":
    unittest.main()
