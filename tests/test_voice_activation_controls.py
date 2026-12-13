"""Local activation admission and real loopback HTTP; no microphone or model process."""

import hashlib
import importlib
import json
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from urllib.parse import urlencode

import test_voice_settings_web as webtest

# Reuse existing real plugin and HTTP fixtures; no global test configuration change.
import test_voice_settings_window as gui

from windows_compute_node.tray.voice_settings_window import VoiceSettingsWindow, form_values


class Assets(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.plugin = gui.plugin_instance()
        core = self.plugin._core_name
        self.assets = importlib.import_module(core + ".reviewed_assets")
        self.profile = importlib.import_module(core + ".voice_profile").VoiceProfile(enabled=True)
        self.models = self.assets.wake_runtime.runtime_paths(self.base)[2]
        voice = self.assets.piper_runtime.model_folder(self.base, "jarvis-high")
        voice.mkdir(parents=True)

        def make(folder, names):
            result = {}
            for name in names:
                raw = ("test only " + name).encode()
                (folder / name).write_bytes(raw)
                result[name] = hashlib.sha256(raw).hexdigest()
            return {"hashes": result, "license_accepted": True}

        self.doc = {
            "version": 1,
            "voices": {"jarvis-high": make(voice, ["model.onnx", "config.json"])},
            "wake": make(self.models, self.assets.wake_runtime.STOCK_FILES),
        }
        self.manifest = self.base / "voice_assets.json"

    def tearDown(self):
        self.plugin.shutdown()
        self.temp.cleanup()

    def write(self):
        self.manifest.write_text(json.dumps(self.doc), encoding="utf-8")

    def test_missing_manifest(self):
        with self.assertRaises(RuntimeError):
            self.assets.resolve(self.base, self.profile, "manual")

    def test_manual_without_tts(self):
        from dataclasses import replace

        self.assertEqual(
            self.assets.resolve(self.base, replace(self.profile, tts_enabled=False), "manual"), {}
        )

    def test_manual_verified(self):
        self.write()
        opts = self.assets.resolve(self.base, self.profile, "manual")
        self.assertEqual(set(opts), {"voice_spec"})
        self.assertEqual(opts["voice_spec"].voice_id, "jarvis-high")

    def test_wake_verified(self):
        self.write()
        opts = self.assets.resolve(self.base, self.profile, "wake")
        self.assertEqual(set(opts), {"voice_spec", "wake_model", "wake_runtime_base"})

    def split(self):
        import shutil

        root = self.base / "voice_reviewed_runtime"
        piper = self.assets.provider_base(self.base, "piper")
        self.assertEqual(piper, self.base)
        root.mkdir()
        piper = self.assets.provider_base(self.base, "piper")
        wake = self.assets.provider_base(self.base, "wake")
        dest = self.assets.piper_runtime.model_folder(piper, "jarvis-high")
        dest.parent.mkdir(parents=True)
        shutil.move(str(self.models / "tts" / "jarvis-high"), str(dest))
        wm = self.assets.wake_runtime.runtime_paths(wake)[2]
        wm.mkdir(parents=True)
        for name in self.assets.wake_runtime.STOCK_FILES:
            shutil.move(str(self.models / name), str(wm / name))
        self.write()
        return piper, wake

    def test_split_runtime_resolution(self):
        piper, wake = self.split()
        opts = self.assets.resolve(self.base, self.profile, "wake")
        self.assertEqual(
            Path(opts["voice_spec"].folder),
            self.assets.piper_runtime.model_folder(piper, "jarvis-high"),
        )
        self.assertEqual(opts["wake_runtime_base"], wake)
        self.assertEqual(
            opts["wake_model"].classifier.path,
            self.assets.wake_runtime.runtime_paths(wake)[2] / "hey_jarvis_v0.1.onnx",
        )

    def test_split_missing_does_not_fall_back(self):
        (self.base / "voice_reviewed_runtime").mkdir()
        self.write()
        with self.assertRaises((ValueError, RuntimeError, OSError)):
            self.assets.resolve(self.base, self.profile, "manual")

    def test_split_status_uses_separate_bases(self):
        piper, wake = self.split()
        with (
            patch.object(self.assets.wake_runtime, "runtime_base", return_value=self.base),
            patch.object(self.assets.wake_runtime, "status") as ws,
            patch.object(self.assets.piper_runtime, "status") as ps,
        ):
            self.plugin._wake_status()
            self.plugin._tts_status()
            ws.assert_called_once_with(wake)
            ps.assert_called_once_with(piper)

    def test_split_no_arbitrary_path(self):
        self.split()
        with self.assertRaises(ValueError):
            self.assets.provider_base(self.base, "../elsewhere")
        self.doc["piper_path"] = "elsewhere"
        self.write()
        with self.assertRaises(ValueError):
            self.assets.resolve(self.base, self.profile, "manual")

    def test_no_license(self):
        self.doc["wake"]["license_accepted"] = False
        self.write()
        with self.assertRaises(ValueError):
            self.assets.resolve(self.base, self.profile, "wake")

    def test_hash_mismatch(self):
        self.doc["voices"]["jarvis-high"]["hashes"]["model.onnx"] = "0" * 64
        self.write()
        with self.assertRaises((ValueError, RuntimeError, OSError)):
            self.assets.resolve(self.base, self.profile, "manual")

    def test_wrong_phrase(self):
        from dataclasses import replace

        self.write()
        with self.assertRaises(ValueError):
            self.assets.resolve(self.base, replace(self.profile, wake_word="Computer"), "wake")

    def test_no_cuda_without_reviewed_mapping(self):
        from dataclasses import replace

        self.write()
        with self.assertRaises(ValueError):
            self.assets.resolve(
                self.base,
                replace(self.profile, piper_backend="cuda", piper_cpu_fallback=False),
                "manual",
            )

    def test_stale_profile_not_started(self):
        path = self.base / "voice_profile.json"
        with patch.object(self.plugin, "local_profile_start") as start:
            with self.assertRaises(RuntimeError):
                self.plugin.local_profile_start_reviewed(
                    path, "manual", expected={}, activity=Mock()
                )
            start.assert_not_called()

    def test_explicit_start_delegates_reviewed_assets(self):
        path = self.base / "voice_profile.json"
        old = self.plugin.local_profile_read(path)
        new = deepcopy(old)
        new.update(enabled=True, tts_enabled=False)
        self.plugin.local_profile_save(path, new, expected=old)
        activity = Mock()
        with patch.object(
            self.plugin, "local_profile_start", return_value={"accepted": True}
        ) as start:
            self.assertTrue(
                self.plugin.local_profile_start_reviewed(
                    path, "manual", expected=new, activity=activity
                )["accepted"]
            )
            start.assert_called_once_with(path, "manual", expected=new, activity=activity)


class Desktop(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.path = Path(self.temp.name) / "voice_profile.json"
        self.plugin = gui.plugin_instance()
        self.activity = Mock()
        self.window = VoiceSettingsWindow(
            gui_host=None,
            profile_path=self.path,
            plugin_provider=lambda: self.plugin,
            activity=self.activity,
        )
        self.window._plugin = self.plugin
        self.window._original = self.plugin.local_profile_read(self.path)
        self.window._vars = {
            k: Mock(get=Mock(return_value=v)) for k, v in form_values(self.window._original).items()
        }
        self.window._status = Mock()

    def tearDown(self):
        self.plugin.shutdown()
        self.temp.cleanup()

    def test_explicit_start(self):
        with patch.object(
            self.plugin, "local_profile_start_reviewed", return_value={"accepted": True}
        ) as start:
            self.window._start_voice("wake")
            self.window._start_thread.join(2)
            start.assert_called_once_with(
                self.path, "wake", expected=self.window._original, activity=self.activity
            )
            self.assertEqual(self.window._start_results.get_nowait(), (self.plugin, None))

    def test_unsaved_edit_blocks_start(self):
        self.window._vars["enabled"].get.return_value = True
        with patch.object(self.plugin, "local_profile_start_reviewed") as start:
            self.window._start_voice("manual")
            start.assert_not_called()
            self.assertIsNone(self.window._start_thread)


class HTTP(unittest.TestCase):
    def setUp(self):
        self.f = webtest.Fixture()
        self.f.api.activity = Mock()

    def tearDown(self):
        self.f.close()

    def post(self, action="manual", origin=True, extra=None):
        headers = {"Content-Type": "application/x-www-form-urlencoded"}
        if origin:
            headers["Origin"] = self.f.origin
        headers.update(extra or {})
        return self.f.request(
            "POST",
            "/voice-settings/control",
            urlencode({"action": action, "expected": json.dumps(self.f.original)}),
            headers,
        )

    def test_local_start(self):
        with patch.object(
            self.f.plugin, "local_profile_start_reviewed", return_value={"accepted": True}
        ) as start:
            self.assertEqual(self.post()[0], 200)
            start.assert_called_once_with(
                self.f.path, "manual", expected=self.f.original, activity=self.f.api.activity
            )

    def test_no_origin(self):
        with patch.object(self.f.plugin, "local_profile_start_reviewed") as start:
            self.assertEqual(self.post(origin=False)[0], 403)
            start.assert_not_called()

    def test_foreign_origin(self):
        with patch.object(self.f.plugin, "local_profile_start_reviewed") as start:
            self.assertEqual(self.post(extra={"Origin": "https://example.org"})[0], 403)
            start.assert_not_called()

    def test_get_does_not_activate(self):
        with patch.object(self.f.plugin, "local_profile_start_reviewed") as start:
            self.assertEqual(self.f.request()[0], 200)
            start.assert_not_called()

    def test_stop(self):
        with patch.object(self.f.plugin, "stop_local") as stop:
            self.assertEqual(self.post("stop")[0], 200)
            stop.assert_called_once_with()

    def test_invalid_action(self):
        with patch.object(self.f.plugin, "local_profile_start_reviewed") as start:
            self.assertEqual(self.post("arbitrary")[0], 400)
            start.assert_not_called()

    def test_error_not_success(self):
        with patch.object(
            self.f.plugin, "local_profile_start_reviewed", side_effect=RuntimeError("test refusal")
        ):
            code, body, _ = self.post()
            self.assertEqual(code, 409)
            self.assertIn("test refusal", body)


if __name__ == "__main__":
    unittest.main(verbosity=2)
