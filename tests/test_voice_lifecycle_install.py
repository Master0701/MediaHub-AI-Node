import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from windows_compute_node.plugins.installer import ComputePluginInstaller, PluginInstallError
from windows_compute_node.runtime_support import voice_lifecycle as l
from windows_compute_node.runtime_support import voice_models as m
from windows_compute_node.runtime_support import voice_runtime as v


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.root = self.base / "runtime"
        self.root.mkdir()
        self.managed = self.base / "python.exe"
        self.managed.write_bytes(b"python")
        self.sources = {}
        specs = []
        for kind, name in [("piper", "tts/a/model.onnx"), ("wake", "hey.onnx")]:
            key = kind + "/" + name
            data = key.encode()
            source = self.base / (kind + ".onnx")
            source.write_bytes(data)
            self.sources[key] = source
            specs.append(
                dict(kind=kind, path=name, bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
            )
        self.enterContext(patch.object(m, "ASSETS", specs))

        def runtime(root, managed, archives, *, approved):
            rows = {}
            for k, s in v.ARCHIVES.items():
                dest = root / k
                reused = dest.exists()
                if not reused:
                    p = dest / "venv/Scripts/python.exe"
                    p.parent.mkdir(parents=True)
                    p.write_bytes(k.encode())
                    (dest / "runtime_receipt.json").write_text(json.dumps(v._marker(k, managed, s)))
                rows[k] = {"python": str(dest / "venv/Scripts/python.exe"), "reused": reused}
            return {"profiles": rows}

        self.enterContext(patch.object(v, "prepare_dev", side_effect=runtime))
        self.enterContext(patch.object(v, "_health", return_value={}))
        self.opts = {"approved": True, "node_stopped": True}

    def prepare(self):
        return l.prepare(self.root, self.managed, {}, self.sources, license_ack=m.ACK, **self.opts)

    def acquire(self, owner="mediahub.other"):
        return l.acquire(self.root, self.managed, owner, **self.opts)

    def release(self, owner=l.OWNER, remove=True):
        return l.release(self.root, owner, remove_unused=remove, **self.opts)

    def test_explicit_approval(self):
        with self.assertRaises(ValueError):
            l.prepare(
                self.root, self.managed, {}, self.sources, license_ack=m.ACK, node_stopped=True
            )
        self.assertEqual(list(self.root.iterdir()), [])

    def test_stopped_node_required(self):
        with self.assertRaises(ValueError):
            l.prepare(self.root, self.managed, {}, self.sources, license_ack=m.ACK, approved=True)

    def test_license(self):
        with self.assertRaises(ValueError):
            l.prepare(self.root, self.managed, {}, self.sources, **self.opts)

    def test_fixed_paths(self):
        r = self.prepare()
        self.assertEqual(r["owners"], [l.OWNER])
        self.assertFalse(r["activation_ready"])
        self.assertFalse((self.root / "voice_assets.json").exists())
        for row in r["paths"].values():
            self.assertTrue(Path(row["python"]).is_file())
            self.assertTrue(Path(row["models"]).is_dir())

    def test_reuse_idempotent(self):
        self.prepare()
        before = (self.root / l.BINDING).read_bytes()
        self.prepare()
        self.assertEqual(before, (self.root / l.BINDING).read_bytes())

    def test_second_consumer(self):
        self.prepare()
        self.acquire()
        self.acquire()
        r = self.release()
        self.assertEqual(r["owners"], ["mediahub.other"])
        self.assertFalse(r["removed"])
        self.assertTrue((self.root / l.RUNTIME).exists())

    def test_last_consumer_removes(self):
        self.prepare()
        self.acquire()
        self.release()
        r = self.release("mediahub.other")
        self.assertEqual(set(r["removed"]), {l.RUNTIME, l.MODELS})
        self.assertTrue(self.managed.exists())
        self.assertTrue(all(x.exists() for x in self.sources.values()))

    def test_retention_selected(self):
        self.prepare()
        r = self.release(remove=False)
        self.assertEqual(r["owners"], [])
        self.assertFalse(r["removed"])
        self.assertTrue((self.root / l.MODELS).exists())
        self.prepare()
        self.assertEqual(set(self.release()["removed"]), {l.RUNTIME, l.MODELS})

    def test_unknown_existing_runtime_not_owned(self):
        v.prepare_dev(self.root / l.RUNTIME, self.managed, {}, approved=True)
        self.prepare()
        r = self.release()
        self.assertEqual(r["retained"][l.RUNTIME], "not_owned")
        self.assertTrue((self.root / l.RUNTIME).exists())

    def test_matching_foreign_model_not_owned(self):
        key = next(iter(self.sources))
        p = self.root / l.MODELS / key
        p.parent.mkdir(parents=True)
        p.write_bytes(self.sources[key].read_bytes())
        self.prepare()
        r = self.release()
        self.assertEqual(r["retained"][l.MODELS], "not_owned")
        self.assertTrue(p.exists())

    def test_changed_file_retained(self):
        self.prepare()
        p = self.root / l.RUNTIME / "piper/venv/Scripts/python.exe"
        p.write_bytes(b"changed")
        r = self.release()
        self.assertEqual(r["retained"][l.RUNTIME], "changed_or_untracked")
        self.assertEqual(p.read_bytes(), b"changed")

    def test_unknown_file_retained(self):
        self.prepare()
        p = self.root / l.MODELS / "foreign.txt"
        p.write_bytes(b"foreign")
        r = self.release()
        self.assertEqual(r["retained"][l.MODELS], "changed_or_untracked")
        self.assertTrue(p.exists())

    def test_hardlink_retained(self):
        self.prepare()
        p = self.root / l.MODELS / "foreign"
        p.hardlink_to(next(iter(self.sources.values())))
        r = self.release()
        self.assertEqual(r["retained"][l.MODELS], "missing_or_unsafe")
        self.assertTrue(p.exists())

    def test_active_manifest_blocks_deletion(self):
        self.prepare()
        (self.root / "voice_assets.json").write_text("{}")
        with_error = self.assertRaises(ValueError)
        with with_error:
            self.release()
        self.assertEqual(l._read(self.root)["owners"], [l.OWNER])

    def test_bad_owner(self):
        self.prepare()
        with self.assertRaises(ValueError):
            self.acquire("../escape")
        with self.assertRaises(ValueError):
            self.release("unknown.consumer")

    def test_corrupt_registry(self):
        self.prepare()
        (self.root / l.BINDING).write_text("{}")
        with self.assertRaises(ValueError):
            self.release()
        self.assertTrue((self.root / l.MODELS).exists())

    def test_concurrent_lock(self):
        lock = self.root / ".voice-managed.lock"
        lock.write_text("other")
        with self.assertRaises(FileExistsError):
            self.prepare()
        self.assertEqual(lock.read_text(), "other")

    def test_other_installer_lock(self):
        d = self.root / l.MODELS
        d.mkdir()
        (d / ".model-install.lock").write_text("other")
        with self.assertRaisesRegex(ValueError, "Another"):
            self.prepare()

    def test_runtime_receipt_mismatch(self):
        self.prepare()
        (self.root / l.RUNTIME / "piper/runtime_receipt.json").write_text("{}")
        with self.assertRaises(ValueError):
            self.acquire()

    def test_installer_gate(self):
        i = ComputePluginInstaller(plugin_root=self.base / "plugins")
        pkg = self.base / "test.mhaiplugin"
        manifest = {
            "id": l.OWNER,
            "package_stage": "inspection_only",
            "version": "0.1.0-dev",
            "catalog": {"auto_install": False},
        }
        with patch.object(i, "inspect_package", return_value=manifest):
            self.assertFalse(
                i.prepare_voice_dev_bundle(
                    pkg,
                    runtime_root=self.root,
                    managed_python=self.managed,
                    archives={},
                    sources=self.sources,
                    license_ack=m.ACK,
                    **self.opts,
                )["activation_ready"]
            )
            self.assertEqual(
                set(
                    i.release_voice_dev_bundle(
                        runtime_root=self.root, remove_unused=True, **self.opts
                    )["removed"]
                ),
                {l.RUNTIME, l.MODELS},
            )
        with (
            patch.object(i, "inspect_package", return_value={"id": "other"}),
            self.assertRaises(PluginInstallError),
        ):
            i.prepare_voice_dev_bundle(
                pkg,
                runtime_root=self.root,
                managed_python=self.managed,
                archives={},
                sources=self.sources,
                license_ack=m.ACK,
                **self.opts,
            )


class BindingTests(unittest.TestCase):
    prepare = LifecycleTests.prepare
    acquire = LifecycleTests.acquire
    release = LifecycleTests.release

    def setUp(self):
        LifecycleTests.setUp(self)
        self.managed = self.root / "private_python" / l.PYTHON_FOLDER / "python.exe"
        self.managed.parent.mkdir(parents=True)
        self.managed.write_bytes(b"python")

    def bind(self, **kw):
        return l.bind(self.root, self.managed, license_ack=m.ACK, **(self.opts | kw))

    def test_bind_selects_only_after_prepare(self):
        with self.assertRaises(ValueError):
            self.bind()
        self.prepare()
        r = self.bind()
        self.assertTrue(r["activation_ready"])
        self.assertFalse(r["capture_started"])
        self.assertFalse(r["production_ready"])
        self.assertTrue(self.bind()["reused"])

    def test_bind_requires_approval(self):
        self.prepare()
        with self.assertRaises(ValueError):
            self.bind(approved=False)
        with self.assertRaises(ValueError):
            self.bind(node_stopped=False)
        with self.assertRaises(ValueError):
            l.bind(self.root, self.managed, **self.opts)
        self.assertFalse((self.root / l.ACTIVE).exists())

    def test_bind_wrong_python(self):
        self.prepare()
        other = self.base / "other.exe"
        other.touch()
        with self.assertRaisesRegex(ValueError, "Shared Python"):
            l.bind(self.root, other, license_ack=m.ACK, **self.opts)

    def test_bind_modified_runtime(self):
        self.prepare()
        (self.root / l.RUNTIME / "piper/venv/Scripts/python.exe").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "unowned or changed"):
            self.bind()

    def test_bound_release_blocked(self):
        self.prepare()
        self.bind()
        with self.assertRaisesRegex(ValueError, "unbind"):
            self.release(remove=False)
        with self.assertRaisesRegex(ValueError, "unbind"):
            self.release()
        self.acquire()
        self.assertEqual(self.release("mediahub.other")["owners"], [l.OWNER])

    def test_unbind_preserves_legacy(self):
        self.prepare()
        self.bind()
        legacy = self.root / "voice_assets.json"
        legacy.write_text("legacy")
        self.assertTrue(l.unbind(self.root, **self.opts)["unbound"])
        self.assertEqual(legacy.read_text(), "legacy")
        self.assertFalse(l.unbind(self.root, **self.opts)["unbound"])
        self.assertFalse((self.root / l.ACTIVE).exists())

    def test_unknown_marker_preserved(self):
        self.prepare()
        marker = self.root / l.ACTIVE
        marker.write_text("{}")
        with self.assertRaises(ValueError):
            self.bind()
        with self.assertRaises(ValueError):
            l.unbind(self.root, **self.opts)
        self.assertEqual(marker.read_text(), "{}")

    def test_installer_binding_wrappers(self):
        self.prepare()
        i = ComputePluginInstaller(plugin_root=self.base / "plugins")
        with self.assertRaises(PluginInstallError):
            i.bind_voice_dev_bundle(
                runtime_root=self.root, managed_python=self.managed, license_ack=m.ACK
            )
        self.assertTrue(
            i.bind_voice_dev_bundle(
                runtime_root=self.root, managed_python=self.managed, license_ack=m.ACK, **self.opts
            )["activation_ready"]
        )
        self.assertTrue(i.unbind_voice_dev_bundle(runtime_root=self.root, **self.opts)["unbound"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
