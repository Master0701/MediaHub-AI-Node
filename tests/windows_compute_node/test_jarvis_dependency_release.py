"""Clean plan regression with official-release metadata and package fixtures."""
import hashlib
import io
import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from windows_compute_node.plugins.dependency_release import API, BASE, PREFIXES, ReleaseDependencies
from windows_compute_node.plugins.installer import PluginInstallError
from windows_compute_node.service.api_server import ComputeNodeAPI


def digest(data):
    return hashlib.sha256(data).hexdigest()


def package(key, deps=()):
    manifest = {
        "id": key, "name": key, "version": "0.1.4", "entrypoint": "plugin:register",
        "plugin_type": "ai_node", "targets": ["windows_compute"],
        "dependencies": [{"id": d, "minimum_version": "0.1.0"} for d in deps],
        "runtime": {"dependencies": [], "isolated": True},
    }
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        archive.writestr("plugin.json", json.dumps(manifest))
    return out.getvalue()


PYTHON = "mediahub.python_runtime"
SPEECH = "mediahub.speech_to_text"
KI = "mediahub.interaktions_ki"


class DependencyReleaseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        env = patch.dict(os.environ, {"MEDIAHUB_COMPUTE_RUNTIME": str(self.root)}, clear=False)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("MEDIAHUB_OFFLINE_ASSET_MANIFEST", None)
        self.api = ComputeNodeAPI(self.root)
        self.assets = {}
        self.requests = []
        self.release = {"tag_name": "v0.5.37", "draft": False, "prerelease": False, "assets": []}
        for key, deps in ((PYTHON, ()), (SPEECH, (PYTHON,)), (KI, ())):
            name = PREFIXES[key] + "0.1.4.mhaiplugin"
            data = package(key, deps)
            for filename, payload in (
                (name, data), (name + ".sha256", f"{digest(data)}  {name}\n".encode())
            ):
                url = BASE + "v0.5.37/" + filename
                self.assets[url] = payload
                self.release["assets"].append({
                    "name": filename, "browser_download_url": url,
                    "size": len(payload), "digest": "sha256:" + digest(payload),
                })
        patcher = patch.object(ReleaseDependencies, "_read", side_effect=self.read)
        patcher.start()
        self.addCleanup(patcher.stop)

    def read(self, url, limit):
        self.requests.append(url)
        return json.dumps(self.release).encode() if url == API else self.assets[url]

    def plan(self, deps):
        data = package("mediahub.fixture", deps)
        return self.api.create_install_plan("fixture.mhaiplugin", data, digest(data), False)

    def test_clean_dependency_order_cancel_no_install(self):
        with patch.object(self.api, "install_plugin_package") as installer:
            plan = self.plan((SPEECH, KI, PYTHON))
            self.assertEqual([s["plugin_id"] for s in plan["plan"]["installation_steps"]],
                             [PYTHON, SPEECH, KI, "mediahub.fixture"])
            self.assertEqual(self.requests.count(API), 1)
            self.assertFalse((self.api.plugin_installer.plugin_root / PYTHON).exists())
            self.api.cancel_install_plan(plan["plan_id"])
            installer.assert_not_called()
            self.assertFalse((self.api._install_plan_dir / plan["plan_id"]).exists())

    def test_confirm_installs_dependencies_before_primary(self):
        primary = package("mediahub.fixture", (PYTHON,))
        with (
            patch.object(self.api, "install_plugin_package") as install,
            patch.object(self.api, "_ensure_managed_python_after_approval"),
        ):
            plan = self.api.create_install_plan(
                "fixture.mhaiplugin", primary, digest(primary), False
            )
            install.assert_not_called()
            installed = []
            def capture(path, **kwargs):
                installed.append(self.api.plugin_installer.inspect_package(path)["id"])
                return {"installed": True}
            install.side_effect = capture
            self.api.confirm_install_plan(plan["plan_id"], digest(primary))
            self.assertEqual(installed, [PYTHON, "mediahub.fixture"])

    def test_modified_bytes_refused_and_plan_cleaned(self):
        url = next(u for u in self.assets if u.endswith("PythonRuntime_v0.1.4.mhaiplugin"))
        self.assets[url] += b"bad"
        with self.assertRaisesRegex(PluginInstallError, "SHA256"):
            self.plan((PYTHON,))
        self.assertEqual(list(self.api._install_plan_dir.iterdir()), [])

    def test_unknown_dependency_no_network(self):
        with self.assertRaises(PluginInstallError):
            self.plan(("other.unknown",))
        self.assertEqual(self.requests, [])

    def test_offline_no_network(self):
        with patch.dict(os.environ, {"MEDIAHUB_OFFLINE_ASSET_MANIFEST": "fixture"}):
            with self.assertRaises(PluginInstallError):
                self.plan((PYTHON,))
        self.assertEqual(self.requests, [])

    def test_installed_dependency_no_network(self):
        target = self.api.plugin_installer.plugin_root / PYTHON
        target.mkdir(parents=True)
        with zipfile.ZipFile(io.BytesIO(package(PYTHON))) as archive:
            (target / "plugin.json").write_bytes(archive.read("plugin.json"))
        plan = self.plan((PYTHON,))
        self.assertEqual(self.requests, [])
        self.assertEqual(len(plan["plan"]["installation_steps"]), 1)

    def test_inconsistent_checksum_refused_even_when_release_digest_matches(self):
        asset = next(
            a for a in self.release["assets"]
            if a["name"].endswith("PythonRuntime_v0.1.4.mhaiplugin.sha256")
        )
        url = asset["browser_download_url"]
        data = b"0" * 64 + b" " + asset["name"].removesuffix(".sha256").encode() + b"\n"
        self.assets[url] = data
        asset["size"] = len(data)
        asset["digest"] = "sha256:" + digest(data)
        with self.assertRaisesRegex(PluginInstallError, "SHA256-Datei"):
            self.plan((PYTHON,))

    def test_voice_plan_fetches_all_missing_regular_dependencies(self):
        raw = package("mediahub.voice_assistant", (PYTHON, SPEECH, KI))
        from windows_compute_node.runtime_support import voice_release_registration

        with (
            patch.object(voice_release_registration, "validate_manifest"),
            patch.object(voice_release_registration, "validate_archive"),
            patch.object(voice_release_registration, "plan_runtime", return_value={}),
            patch.object(self.api, "_stage_interaktions_ki_tools", return_value=None),
        ):
            plan = self.api.create_install_plan(
                "voice.mhaiplugin", raw, digest(raw), False, speech_profile="cpu",
            )
        self.assertEqual([s["plugin_id"] for s in plan["plan"]["installation_steps"]],
                         [PYTHON, SPEECH, KI, "mediahub.voice_assistant"])

    def test_redirect_to_http_or_other_host_refused(self):
        from windows_compute_node.plugins.dependency_release import _ReleaseRedirect
        handler = _ReleaseRedirect()
        for url in ("http://github.com/x", "https://example.com/x"):
            with self.assertRaises(PluginInstallError):
                handler.redirect_request(None, None, 302, "", {}, url)
