"""Real HTTP handler with isolated local profile, no models, no installed Node."""

import importlib.util
import json
import os
import sys
import tempfile
import threading
import unittest
from copy import deepcopy
from email.message import Message
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlencode

NODE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(NODE))
VOICE = (
    Path(sys.argv.pop(1)).resolve()
    if __name__ == "__main__"
    else Path(os.environ.get("MEDIAHUB_PLUGINS_SOURCE", str(NODE.parent / "MediaHub-Plugins")))
    / "ai_node_plugins" / "voice_assistant"
)

from windows_compute_node.service import voice_settings_web as web  # noqa: E402
from windows_compute_node.service.api_server import RequestHandler  # noqa: E402
from windows_compute_node.tray.voice_settings_window import form_values  # noqa: E402
from windows_compute_node.workers.registry import WorkerRegistry  # noqa: E402


def plugin_instance():
    spec = importlib.util.spec_from_file_location("_voice_web_test_plugin", VOICE / "plugin.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    plugin = module.MediaHubVoiceAssistantPlugin()
    plugin.register(
        {"plugin_id": module.PLUGIN_ID, "plugin_version": "0.0.0", "workers": WorkerRegistry()}
    )
    return plugin


class Fixture:
    def __init__(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "voice_profile.json"
        self.plugin = plugin_instance()
        self.original = self.plugin.local_profile_read(self.path)
        self.api = SimpleNamespace(
            runtime_dir=Path(self.temp.name),
            plugin_loader=SimpleNamespace(instances={web.PLUGIN_ID: self.plugin}),
        )

        class Handler(RequestHandler):
            api = self.api

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.host = f"127.0.0.1:{self.server.server_port}"
        self.origin = "http://" + self.host

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(3)
        self.plugin.shutdown()
        self.temp.cleanup()

    def request(self, method="GET", path=web.PATH, body=None, headers=None):
        conn = HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        try:
            conn.request(method, path, body=body, headers=headers or {})
            res = conn.getresponse()
            return res.status, res.read().decode(), dict(res.getheaders())
        finally:
            conn.close()

    def form(self, profile=None, **changes):
        p = self.original if profile is None else profile
        values = form_values(p)
        values.update(changes)
        return urlencode(
            {
                "expected": json.dumps(p),
                **{
                    k: ("true" if v else "false") if type(v) is bool else v
                    for k, v in values.items()
                },
            }
        )

    def post(self, body=None, origin=True, headers=None):
        h = {"Content-Type": "application/x-www-form-urlencoded"}
        if origin:
            h["Origin"] = self.origin
        h.update(headers or {})
        return self.request("POST", body=self.form() if body is None else body, headers=h)


class Tests(unittest.TestCase):
    def setUp(self):
        self.f = Fixture()
        self.addCleanup(self.f.close)

    def test_page_all_fields_and_theme(self):
        code, body, h = self.f.request()
        self.assertEqual(code, 200)
        for field in form_values(self.f.original):
            self.assertIn(f'name="{field}"', body)
        for group in ("Allgemein", "KI-Modelle", "Stimme", "Aufnahme", "#48c7ff", "#11151d"):
            self.assertIn(group, body)
        self.assertIn("no-store", h["Cache-Control"])
        self.assertEqual(h["X-Frame-Options"], "DENY")
        self.assertIn("frame-ancestors 'none'", h["Content-Security-Policy"])
        self.assertFalse(self.f.path.exists())

    def test_live(self):
        code, body, _ = self.f.request(path=web.PATH + "/live")
        self.assertEqual(code, 200)
        self.assertIn("Aus", json.loads(body)["status"])

    def test_save_reload_no_activation(self):
        with (
            patch.object(self.f.plugin, "start_local", side_effect=AssertionError("capture")),
            patch.object(self.f.plugin, "configure_dialog", side_effect=AssertionError("provider")),
        ):
            code, body, _ = self.f.post(
                self.f.form(enabled=True, chat_context="8192", **{"tts.volume": "75"})
            )
            self.assertEqual(code, 200, body)
            saved = self.f.plugin.local_profile_read(self.f.path)
            self.assertTrue(saved["enabled"])
            self.assertEqual(saved["chat_context"], 8192)
            self.assertEqual(saved["tts"]["volume"], 0.75)
            self.assertFalse(self.f.plugin._local.status()["running"])
            self.assertEqual(list(self.f.path.parent.iterdir()), [self.f.path])
            self.assertIn('value="75"', self.f.request()[1])

    def test_invalid_value(self):
        self.assertEqual(self.f.post(self.f.form(chat_idle_seconds="99999"))[0], 400)
        self.assertFalse(self.f.path.exists())

    def test_stale_desktop_save(self):
        p = deepcopy(self.f.original)
        p["chat_context"] = 8192
        self.f.plugin.local_profile_save(self.f.path, p, expected=self.f.original)
        self.assertEqual(self.f.post()[0], 409)
        self.assertEqual(self.f.plugin.local_profile_read(self.f.path), p)

    def test_missing_origin(self):
        self.assertEqual(self.f.post(origin=False)[0], 403)
        self.assertFalse(self.f.path.exists())

    def test_wrong_origin(self):
        self.assertEqual(self.f.post(headers={"Origin": "http://evil.test"})[0], 403)
        self.assertFalse(self.f.path.exists())

    def test_host_rebinding(self):
        self.assertEqual(self.f.request(headers={"Host": "evil.test"})[0], 403)
        self.assertFalse(self.f.path.exists())

    def test_nonlocal_address(self):
        h = Message()
        h["Host"] = self.f.host
        h["Origin"] = self.f.origin
        fake = SimpleNamespace(
            client_address=("192.168.1.20", 123), headers=h, server=self.f.server
        )
        self.assertFalse(web.allowed(fake))
        self.assertFalse(web.allowed(fake, write=True))

    def test_malformed_form(self):
        self.assertEqual(self.f.post(self.f.form() + "&enabled=true")[0], 400)
        self.assertFalse(self.f.path.exists())
        self.assertEqual(self.f.post(headers={"Content-Type": "application/json"})[0], 400)

    def test_missing_plugin(self):
        self.f.api.plugin_loader.instances.clear()
        self.assertEqual(self.f.request()[0], 404)
        self.assertEqual(self.f.post()[0], 404)
        h = Message()
        h["Host"] = self.f.host
        fake = SimpleNamespace(
            client_address=("127.0.0.1", 123), headers=h, server=self.f.server, api=self.f.api
        )
        self.assertEqual(web.status_link(fake), "")
        self.f.api.plugin_loader.instances[web.PLUGIN_ID] = self.f.plugin
        self.assertIn("/voice-settings", web.status_link(fake))

    def test_html_escapes(self):
        p = deepcopy(self.f.original)
        p["microphone_name"] = "<script>alert(1)</script>"
        p["wake_word"] = '"<img src=x>"'
        page = web.render(p, [{"name": "<script>alert(1)</script>"}], "Status <b>")
        self.assertNotIn("<script>alert(1)</script>", page)
        self.assertNotIn("<img src=x>", page)
        self.assertIn("&lt;script&gt;", page)


def preview():
    import webbrowser

    f = Fixture()
    try:
        print("Isolierte Vorschau: " + f.origin + web.PATH, flush=True)
        webbrowser.open(f.origin + web.PATH)
        input("Zum Beenden der Browser-Vorschau ENTER druecken: ")
        f.plugin.local_profile_read(f.path)
        print(
            json.dumps(
                {
                    "profile_saved": f.path.exists(),
                    "profile_reloaded": True,
                    "capture_running": f.plugin._local.status()["running"],
                }
            ),
            flush=True,
        )
    finally:
        f.close()


if __name__ == "__main__":
    if "--preview" in sys.argv:
        preview()
    else:
        unittest.main(verbosity=2)
