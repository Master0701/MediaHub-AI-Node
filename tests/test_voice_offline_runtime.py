import hashlib
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from windows_compute_node.plugins.installer import ComputePluginInstaller, PluginInstallError
from windows_compute_node.runtime_support import voice_runtime as v


class OfflineTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.root = self.base / "runtime"
        self.managed = self.base / "python.exe"
        self.managed.write_bytes(b"python")
        self.archives = {}
        self.spec = {}
        for kind in ("piper", "wake"):
            data = kind.encode()
            wheel = {
                "name": kind,
                "version": "1",
                "filename": kind + "-1-py3-none-any.whl",
                "bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
            }
            spec = {"wheels": [wheel]}
            file = self.base / (kind + ".zip")
            with zipfile.ZipFile(file, "w") as z:
                z.writestr("README.txt", "DEV")
                z.writestr("wheel_manifest.json", "{}")
                z.writestr("requirements.lock", v._lock_text(spec))
                z.writestr("wheels/" + wheel["filename"], data)
            spec.update(
                bytes=file.stat().st_size, sha256=hashlib.sha256(file.read_bytes()).hexdigest()
            )
            self.spec[kind] = spec
            self.archives[kind] = file
        self.run = self.enterContext(patch.object(v, "_run", return_value=""))
        self.health = self.enterContext(
            patch.object(
                v,
                "_health",
                side_effect=lambda kind, root, managed, spec: {
                    "python": str(root / "venv/Scripts/python.exe"),
                    "health": {},
                },
            )
        )
        self.enterContext(patch.object(v, "ARCHIVES", self.spec))
        self.enterContext(patch.object(v, "_is_windows", return_value=True))

    def prepare(self):
        return v.prepare_dev(self.root, self.managed, self.archives, approved=True)

    def test_explicit_approval(self):
        with self.assertRaises(ValueError):
            v.prepare_dev(self.root, self.managed, self.archives)
        self.assertFalse(self.root.exists())
        self.run.assert_not_called()

    def test_windows_only(self):
        with patch.object(v, "_is_windows", return_value=False), self.assertRaises(ValueError):
            self.prepare()
        self.assertFalse(self.root.exists())

    def test_both_archives(self):
        self.archives.pop("wake")
        with self.assertRaises(ValueError):
            self.prepare()
        self.assertFalse(self.root.exists())

    def test_exact_hash(self):
        self.spec["wake"]["sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "SHA256"):
            self.prepare()
        self.assertFalse((self.root / "piper").exists())
        self.assertFalse((self.root / ".voice-runtime-install.lock").exists())

    def test_extra_member(self):
        file = self.archives["wake"]
        with zipfile.ZipFile(file, "a") as z:
            z.writestr("../evil", "bad")
        self.spec["wake"].update(
            bytes=file.stat().st_size, sha256=hashlib.sha256(file.read_bytes()).hexdigest()
        )
        with self.assertRaisesRegex(ValueError, "contents"):
            self.prepare()
        self.assertFalse((self.root / "piper").exists())

    def test_wheel_hash(self):
        file = self.archives["wake"]
        spec = self.spec["wake"]
        spec["wheels"][0]["sha256"] = "0" * 64
        with zipfile.ZipFile(file, "w") as z:
            z.writestr("README.txt", "DEV")
            z.writestr("wheel_manifest.json", "{}")
            z.writestr("requirements.lock", v._lock_text(spec))
            z.writestr("wheels/" + spec["wheels"][0]["filename"], b"wake")
        spec.update(bytes=file.stat().st_size, sha256=hashlib.sha256(file.read_bytes()).hexdigest())
        with self.assertRaisesRegex(ValueError, "Wheel hash"):
            self.prepare()

    def test_install_separate_offline(self):
        r = self.prepare()
        self.assertTrue(r["ready"])
        self.assertFalse(r["production_ready"])
        self.assertFalse(r["models_ready"])
        self.assertNotEqual(r["profiles"]["piper"]["python"], r["profiles"]["wake"]["python"])
        installs = [c.args[0] for c in self.run.call_args_list if "install" in c.args[0]]
        self.assertEqual(len(installs), 2)
        self.assertTrue(
            all(
                "--no-index" in a and "--require-hashes" in a and "--no-deps" in a for a in installs
            )
        )

    def test_reuse(self):
        self.prepare()
        self.run.reset_mock()
        r = self.prepare()
        self.assertTrue(all(x["reused"] for x in r["profiles"].values()))
        self.assertFalse(any("install" in c.args[0] for c in self.run.call_args_list))

    def test_existing_unrecognized_preserved(self):
        target = self.root / "wake"
        target.mkdir(parents=True)
        file = target / "keep"
        file.write_text("safe")
        with self.assertRaisesRegex(ValueError, "no overwrite"):
            self.prepare()
        self.assertEqual(file.read_text(), "safe")
        self.assertFalse((self.root / "piper").exists())

    def test_failed_health_rolls_back_new(self):
        self.health.side_effect = RuntimeError("health failed")
        with self.assertRaises(RuntimeError):
            self.prepare()
        self.assertFalse((self.root / "piper").exists())
        self.assertFalse((self.root / "wake").exists())

    def test_existing_reused_preserved_on_second_failure(self):
        self.prepare()
        import shutil

        shutil.rmtree(self.root / "wake")
        self.health.side_effect = lambda kind, *a: (
            {} if kind == "piper" else (_ for _ in ()).throw(RuntimeError("failed"))
        )
        with self.assertRaises(RuntimeError):
            self.prepare()
        self.assertTrue((self.root / "piper/runtime_receipt.json").is_file())
        self.assertFalse((self.root / "wake").exists())

    def test_lock(self):
        self.root.mkdir()
        lock = self.root / ".voice-runtime-install.lock"
        lock.write_text("other")
        with self.assertRaises(FileExistsError):
            self.prepare()
        self.assertEqual(lock.read_text(), "other")

    def test_installer_private_entry(self):
        i = ComputePluginInstaller(plugin_root=self.base / "plugins")
        manifest = {
            "id": "mediahub.voice_assistant",
            "package_stage": "inspection_only",
            "version": "0.1.0-dev",
            "catalog": {"auto_install": False},
        }
        with patch.object(i, "inspect_package", return_value=manifest):
            with self.assertRaises(PluginInstallError):
                i.prepare_voice_dev_runtime(
                    self.base / "test.mhaiplugin",
                    runtime_root=self.root,
                    managed_python=self.managed,
                    archives=self.archives,
                )
            self.assertTrue(
                i.prepare_voice_dev_runtime(
                    self.base / "test.mhaiplugin",
                    runtime_root=self.root,
                    managed_python=self.managed,
                    archives=self.archives,
                    approved=True,
                )["ready"]
            )
            with self.assertRaisesRegex(PluginInstallError, "Produktionsinstallation"):
                i.install(self.base / "test.mhaiplugin")

    def test_other_plugin_refused(self):
        i = ComputePluginInstaller(plugin_root=self.base / "plugins")
        with (
            patch.object(i, "inspect_package", return_value={"id": "other"}),
            self.assertRaises(PluginInstallError),
        ):
            i.prepare_voice_dev_runtime(
                self.base / "test.mhaiplugin",
                runtime_root=self.root,
                managed_python=self.managed,
                archives=self.archives,
                approved=True,
            )
        self.assertFalse(self.root.exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
