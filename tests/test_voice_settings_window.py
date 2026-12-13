"""Local profile editor tests and isolated visual preview (no inference)."""

import importlib.util
import json
import os
import sys
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

NODE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(NODE))
VOICE = (
    Path(sys.argv.pop(1)).resolve()
    if __name__ == "__main__"
    else Path(os.environ.get("MEDIAHUB_PLUGINS_SOURCE", str(NODE.parent / "MediaHub-Plugins")))
    / "ai_node_plugins" / "voice_assistant"
)
from windows_compute_node.tray.voice_settings_window import (  # noqa: E402
    DEFAULT_DEVICE,
    VoiceSettingsWindow,
    device_choices,
    form_values,
    profile_from_form,
)
from windows_compute_node.workers.registry import WorkerRegistry  # noqa: E402


def plugin_instance():
    spec = importlib.util.spec_from_file_location("_voice_gui_test_plugin", VOICE / "plugin.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    plugin = module.MediaHubVoiceAssistantPlugin()
    plugin.register(
        {"plugin_id": module.PLUGIN_ID, "plugin_version": "0.0.0", "workers": WorkerRegistry()}
    )
    return plugin


@unittest.skipUnless(
    (VOICE / "plugin.py").is_file(), "Voice-Assistant DEV repository not available"
)
class Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "voice_profile.json"
        self.plugin = plugin_instance()
        self.original = self.plugin.local_profile_read(self.path)

    def tearDown(self):
        self.plugin.shutdown()
        self.temp.cleanup()

    def save(self, profile):
        self.plugin.local_profile_save(self.path, profile, expected=self.original)

    def test_default_no_write(self):
        self.assertFalse(self.original["enabled"])
        self.assertFalse(self.path.exists())
        self.assertFalse(self.plugin._local.status()["running"])

    def test_form_roundtrip(self):
        self.assertEqual(
            profile_from_form(self.original, form_values(self.original)), self.original
        )

    def test_complete_field_coverage(self):
        def flatten(obj, prefix=""):
            return {
                k
                for a, v in obj.items()
                for k in (flatten(v, prefix + a + ".") if isinstance(v, dict) else [prefix + a])
            }

        self.assertEqual(set(form_values(self.original)), flatten(self.original))

    def test_display_units(self):
        values = form_values(self.original)
        values.update(
            {"tts.speed": "95,5", "capture.silence_frames": "1,4", "chat_context": "8192"}
        )
        result = profile_from_form(self.original, values)
        self.assertAlmostEqual(result["tts"]["speed"], 0.955)
        self.assertEqual(result["capture"]["silence_frames"], 14)
        self.assertEqual(result["chat_context"], 8192)

    def test_fractional_frame_rejected(self):
        values = form_values(self.original)
        values["capture.silence_frames"] = "1.25"
        with self.assertRaises(ValueError):
            profile_from_form(self.original, values)

    def test_save_reload_no_activation(self):
        result = deepcopy(self.original)
        result.update(enabled=True, chat_context=8192)
        with (
            patch.object(
                self.plugin, "start_local", side_effect=AssertionError("unexpected activation")
            ),
            patch.object(
                self.plugin,
                "configure_dialog",
                side_effect=AssertionError("unexpected provider setup"),
            ),
        ):
            self.save(result)
            self.assertEqual(self.plugin.local_profile_read(self.path), result)
        self.assertFalse(self.plugin._local.status()["running"])
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_invalid_profile_not_written(self):
        result = deepcopy(self.original)
        result["chat_idle_seconds"] = 99999
        with self.assertRaises(ValueError):
            self.save(result)
        self.assertFalse(self.path.exists())

    def test_stale_edit_refused(self):
        result = deepcopy(self.original)
        result["chat_idle_seconds"] = 500
        self.save(result)
        with self.assertRaises(RuntimeError):
            self.save(self.original)
        self.assertEqual(self.plugin.local_profile_read(self.path), result)

    def test_corrupt_profile_refused(self):
        self.path.write_bytes(b"broken")
        with self.assertRaises(ValueError):
            self.save(self.original)
        self.assertEqual(self.path.read_bytes(), b"broken")

    def test_device_preserved(self):
        names = device_choices([{"name": "ASUS"}, {"name": "ASUS"}], "Saved mic")
        self.assertEqual(names, [DEFAULT_DEVICE, "ASUS", "Saved mic"])
        values = form_values(self.original)
        values["microphone_name"] = "Saved mic"
        self.assertEqual(profile_from_form(self.original, values)["microphone_name"], "Saved mic")

    def test_default_device(self):
        self.assertEqual(form_values(self.original)["microphone_name"], DEFAULT_DEVICE)
        self.assertIsNone(
            profile_from_form(self.original, form_values(self.original))["microphone_name"]
        )

    def test_optional_plugin(self):
        current = [None]
        window = VoiceSettingsWindow(
            gui_host=None, profile_path=self.path, plugin_provider=lambda: current[0]
        )
        self.assertFalse(window.available())
        current[0] = object()
        self.assertFalse(window.available())
        current[0] = self.plugin
        self.assertTrue(window.available())

    def test_retired_plugin_refused(self):
        self.plugin.shutdown()
        with self.assertRaises(RuntimeError):
            self.plugin.local_profile_read(self.path)
        with self.assertRaises(RuntimeError):
            self.save(self.original)

    def test_device_enumeration_is_read_only(self):
        import importlib

        capture = importlib.import_module(self.plugin._core_name + ".windows_capture")
        api = object()
        with (
            patch.object(sys, "platform", "win32"),
            patch.object(capture, "winmm", return_value=api),
            patch.object(
                capture, "mic_devices", return_value=[{"id": 0, "name": "ASUS"}]
            ) as devices,
            patch.object(
                capture, "capture_microphone", side_effect=AssertionError("unexpected capture")
            ),
        ):
            self.assertEqual(self.plugin.local_profile_devices(), [{"id": 0, "name": "ASUS"}])
            devices.assert_called_once_with(api)

    def test_stale_plugin_window_save_refused(self):
        from types import SimpleNamespace

        window = VoiceSettingsWindow(
            gui_host=None, profile_path=self.path, plugin_provider=lambda: None
        )
        window._plugin = self.plugin
        window._original = self.original
        window._vars = {
            key: SimpleNamespace(get=lambda value=value: value)
            for key, value in form_values(self.original).items()
        }
        with patch("windows_compute_node.tray.voice_settings_window.messagebox.showerror") as error:
            window._save()
            error.assert_called_once()
        self.assertFalse(self.path.exists())

    def test_no_remote_profile_job(self):
        with self.assertRaises(ValueError):
            self.plugin.handle({"job_type": "voice_assistant_profile_save", "payload": {}})

    def _providers(self):
        for plugin, job in [
            ("mediahub.speech_to_text", "speech_to_text"),
            ("mediahub.interaktions_ki", "chat"),
        ]:
            self.plugin._workers.register(
                worker_id=plugin + ".worker",
                name=plugin,
                job_types=[job],
                handler=lambda r: None,
                metadata={"plugin_id": plugin},
            )

    def test_live_initial(self):
        result = self.plugin.local_live_status()
        self.assertEqual(result["state"], "ready")
        self.assertEqual(result["phase"], "off")
        self.assertFalse(result["capture_requested"])
        self.assertFalse(result["local"]["running"])
        self.assertFalse(result["speech_registered"])

    def test_live_registry(self):
        self._providers()
        result = self.plugin.local_live_status()
        self.assertTrue(result["speech_registered"] and result["chat_registered"])
        self.assertFalse(result["dialog_enabled"])

    def test_live_busy_nonblocking(self):
        import threading

        results = []
        with self.plugin._lock:
            thread = threading.Thread(
                target=lambda: results.append(self.plugin.local_live_status())
            )
            thread.start()
            thread.join(2)
            self.assertFalse(thread.is_alive())
        self.assertEqual(results, [{"state": "busy"}])

    def test_live_retired(self):
        self.plugin.shutdown()
        self.assertNotIn("local", self.plugin.local_live_status())

    def test_preflight_disabled(self):
        with self.assertRaises(ValueError):
            self.plugin.local_profile_preflight(self.path, "manual")

    def test_preflight_no_microphone(self):
        result = deepcopy(self.original)
        result["enabled"] = True
        self.save(result)
        with patch.object(self.plugin, "local_profile_devices", return_value=[]):
            self.assertEqual(
                self.plugin.local_profile_preflight(self.path, "manual")["reason"], "no_microphone"
            )

    def test_preflight_missing_provider(self):
        result = deepcopy(self.original)
        result["enabled"] = True
        self.save(result)
        with patch.object(
            self.plugin, "local_profile_devices", return_value=[{"id": 0, "name": "ASUS"}]
        ):
            with self.assertRaises(RuntimeError):
                self.plugin.local_profile_preflight(self.path, "manual")

    def test_preflight_success_never_activates(self):
        result = deepcopy(self.original)
        result.update(enabled=True, microphone_name="ASUS", chat_context=8192)
        self.save(result)
        self._providers()
        with (
            patch.object(
                self.plugin, "local_profile_devices", return_value=[{"id": 3, "name": "ASUS"}]
            ),
            patch.object(self.plugin, "start_local", side_effect=AssertionError("capture")),
            patch.object(self.plugin, "configure_dialog", side_effect=AssertionError("configure")),
        ):
            check = self.plugin.local_profile_preflight(self.path, "wake")
        self.assertTrue(check["ok"])
        self.assertFalse(check["activation_verified"])
        self.assertEqual(check["device"], 3)
        self.assertEqual(check["provider_preferences"]["chat_context"], 8192)
        self.assertFalse(self.plugin._local.status()["running"])

    def test_preflight_ambiguous_mic(self):
        result = deepcopy(self.original)
        result.update(enabled=True, microphone_name="ASUS")
        self.save(result)
        with patch.object(
            self.plugin,
            "local_profile_devices",
            return_value=[{"id": 0, "name": "ASUS"}, {"id": 1, "name": "ASUS"}],
        ):
            with self.assertRaises(ValueError):
                self.plugin.local_profile_preflight(self.path, "manual")

    def test_preflight_stale_profile(self):
        result = deepcopy(self.original)
        result["enabled"] = True
        self.save(result)
        self.assertEqual(
            self.plugin.local_profile_preflight(self.path, "manual", expected=self.original)[
                "reason"
            ],
            "profile_changed",
        )

    def test_gui_stop_uses_local_plugin(self):
        from unittest.mock import Mock

        window = VoiceSettingsWindow(
            gui_host=None, profile_path=self.path, plugin_provider=lambda: self.plugin
        )
        window._plugin = self.plugin
        window._stop_button = Mock()
        window._status = Mock()
        with patch.object(self.plugin, "stop_local") as stop:
            window._stop_voice()
            window._stop_thread.join(2)
            self.assertFalse(window._stop_thread.is_alive())
            stop.assert_called_once_with()
        self.assertEqual(window._stop_results.get_nowait(), (self.plugin, None))

    def test_live_text(self):
        from windows_compute_node.tray.voice_settings_window import live_text

        self.assertIn("beschäftigt", live_text({"state": "busy"}))
        self.assertIn(
            "Freigabe unbestätigt",
            live_text({"state": "ready", "local": {"cleanup_uncertain": True}}),
        )
        self.assertIn(
            "Warte auf Aktivierungswort",
            live_text({"state": "ready", "phase": "armed", "local": {"running": True}}),
        )


class PreviewHost:
    def __init__(self, root):
        self.root = root

    def submit(self, callback):
        callback()


def preview(smoke=False):
    import tkinter as tk
    from tkinter import ttk

    plugin = plugin_instance()
    try:
        with tempfile.TemporaryDirectory(prefix="mh-voice-preview-") as folder:
            path = Path(folder) / "voice_profile.json"
            root = tk.Tk()
            root.title("VA-006b – isolierte GUI-Prüfung")
            root.geometry("470x200")
            saved = []
            editor = VoiceSettingsWindow(
                gui_host=PreviewHost(root),
                profile_path=path,
                plugin_provider=lambda: plugin,
                on_saved=lambda: saved.append(True),
            )
            try:
                ttk.Label(
                    root,
                    text="Testprofil – keine produktiven Einstellungen, kein Mikrofonstart.",
                    wraplength=430,
                    padding=12,
                ).pack()
                ttk.Button(
                    root, text="Sprachprofil öffnen / erneut laden", command=editor.show
                ).pack(pady=5)
                ttk.Button(root, text="Vorschau beenden", command=root.quit).pack(pady=5)
                editor.show()
                root.update()
                if smoke:
                    assert editor._window is not None and len(editor._vars) == len(
                        form_values(plugin.local_profile_read(path))
                    )
                    editor._vars["chat_idle_seconds"].set("420")
                    editor._vars["tts.speed"].set("95")
                    editor._save()
                    root.update()
                    assert path.exists() and saved == [True]
                    editor.close()
                    editor.show()
                    root.update()
                    assert editor._vars["chat_idle_seconds"].get() == "420"
                    assert editor._vars["tts.speed"].get() == "95"
                else:
                    root.mainloop()
                print(
                    json.dumps(
                        {
                            "preview": "smoke" if smoke else "manual",
                            "saved_count": len(saved),
                            "profile_reloaded": bool(saved)
                            and path.exists()
                            and plugin.local_profile_read(path) is not None,
                            "microphone_active": plugin._local.status()["running"],
                        },
                        ensure_ascii=False,
                    ),
                    flush=True,
                )
                assert not plugin._local.status()["running"]
            finally:
                editor.close()
                root.destroy()
    finally:
        plugin.shutdown()


if __name__ == "__main__":
    if "--smoke" in sys.argv:
        preview(True)
    elif "--preview" in sys.argv:
        preview()
    else:
        unittest.main(verbosity=2)
