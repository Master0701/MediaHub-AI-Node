import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from windows_compute_node.plugins.installer import ComputePluginInstaller, PluginInstallError
from windows_compute_node.runtime_support import voice_models as m


class ModelInstallTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.root = self.base / "runtime"
        self.root.mkdir()
        self.store = self.root / "voice_managed_models"
        self.sources = {}
        self.spec = []
        for kind, name in [
            ("piper", "tts/a/model.onnx"),
            ("piper", "tts/a/config.json"),
            ("wake", "hey.onnx"),
        ]:
            key = kind + "/" + name
            data = key.encode()
            source = self.base / (str(len(self.spec)) + ".bin")
            source.write_bytes(data)
            self.sources[key] = source
            self.spec.append(
                dict(kind=kind, path=name, bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
            )
        self.enterContext(patch.object(m, "ASSETS", self.spec))

    def prepare(self, sources=None):
        return m.prepare_dev(
            self.root,
            self.sources if sources is None else sources,
            approved=True,
            license_ack=m.ACK,
        )

    def test_no_implicit_approval(self):
        with self.assertRaises(ValueError):
            m.prepare_dev(self.root, self.sources)
        self.assertFalse(self.store.exists())

    def test_no_implicit_license(self):
        with self.assertRaises(ValueError):
            m.prepare_dev(self.root, self.sources, approved=True)
        self.assertFalse(self.store.exists())

    def test_copy_and_receipt(self):
        result = self.prepare()
        self.assertTrue(result["models_verified"])
        self.assertFalse(result["activation_ready"])
        self.assertFalse(result["redistribution_approved"])
        self.assertTrue(
            all(x["created_by_installer"] and not x["reused"] for x in result["assets"])
        )
        self.assertFalse((self.root / "voice_assets.json").exists())
        for key, path in self.sources.items():
            self.assertEqual((self.store / key).read_bytes(), path.read_bytes())

    def test_reuse_without_source(self):
        self.prepare()
        result = self.prepare({})
        self.assertTrue(all(x["reused"] and x["created_by_installer"] for x in result["assets"]))

    def test_adopt_matching_without_ownership(self):
        key = next(iter(self.sources))
        target = self.store / key
        target.parent.mkdir(parents=True)
        target.write_bytes(self.sources[key].read_bytes())
        rows = self.prepare()["assets"]
        row = next(x for x in rows if m._key(x) == key)
        self.assertTrue(row["reused"])
        self.assertFalse(row["created_by_installer"])
        self.assertFalse(
            next(x for x in self.prepare({})["assets"] if m._key(x) == key)["created_by_installer"]
        )

    def test_missing_source(self):
        self.sources.pop(next(iter(self.sources)))
        with self.assertRaisesRegex(ValueError, "source missing"):
            self.prepare()
        self.assertEqual(list(self.store.iterdir()), [])

    def test_wrong_hash(self):
        path = list(self.sources.values())[-1]
        path.write_bytes(b"x" * path.stat().st_size)
        with self.assertRaisesRegex(ValueError, "SHA256"):
            self.prepare()
        self.assertEqual(list(self.store.iterdir()), [])

    def test_wrong_existing_preserved(self):
        key = next(iter(self.sources))
        target = self.store / key
        target.parent.mkdir(parents=True)
        target.write_bytes(b"unknown")
        with self.assertRaises(ValueError):
            self.prepare()
        self.assertEqual(target.read_bytes(), b"unknown")

    def test_rollback_copy_failure(self):
        original = m.shutil.copyfileobj
        calls = []

        def copy(src, dst):
            calls.append(1)
            if len(calls) == 2:
                raise OSError("disk error")
            original(src, dst)

        with patch.object(m.shutil, "copyfileobj", side_effect=copy), self.assertRaises(OSError):
            self.prepare()
        self.assertEqual(list(self.store.iterdir()), [])
        self.assertTrue(all(x.is_file() for x in self.sources.values()))

    def test_unknown_receipt(self):
        self.store.mkdir()
        receipt = self.store / "model_receipt.json"
        receipt.write_text("{}")
        with self.assertRaises(ValueError):
            self.prepare()
        self.assertEqual(receipt.read_text(), "{}")

    def test_lock(self):
        self.store.mkdir()
        lock = self.store / ".model-install.lock"
        lock.write_text("other")
        with self.assertRaises(FileExistsError):
            self.prepare()
        self.assertEqual(lock.read_text(), "other")

    def test_unknown_source_key(self):
        with self.assertRaises(ValueError):
            self.prepare({"../unknown": self.base})
        self.assertFalse(self.store.exists())

    def test_removed_recorded_file(self):
        self.prepare()
        key = next(iter(self.sources))
        (self.store / key).unlink()
        with self.assertRaisesRegex(ValueError, "recorded model missing"):
            self.prepare()
        self.assertFalse((self.store / key).exists())

    def test_installer_gate(self):
        i = ComputePluginInstaller(plugin_root=self.base / "plugins")
        manifest = {
            "id": "mediahub.voice_assistant",
            "package_stage": "inspection_only",
            "version": "0.1.0-dev",
            "catalog": {"auto_install": False},
        }
        with patch.object(i, "inspect_package", return_value=manifest):
            with self.assertRaises(PluginInstallError):
                i.prepare_voice_dev_models(
                    self.base / "test.mhaiplugin", runtime_root=self.root, sources=self.sources
                )
            self.assertTrue(
                i.prepare_voice_dev_models(
                    self.base / "test.mhaiplugin",
                    runtime_root=self.root,
                    sources=self.sources,
                    approved=True,
                    license_ack=m.ACK,
                )["models_verified"]
            )
        with (
            patch.object(i, "inspect_package", return_value={"id": "other"}),
            self.assertRaises(PluginInstallError),
        ):
            i.prepare_voice_dev_models(
                self.base / "test.mhaiplugin",
                runtime_root=self.root,
                sources=self.sources,
                approved=True,
                license_ack=m.ACK,
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
