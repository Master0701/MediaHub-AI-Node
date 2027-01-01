"""Fetch missing regular Node dependencies from official Plugin release assets."""
from __future__ import annotations

import hashlib
import json
import os
import re
import urllib.parse
import urllib.request
from pathlib import Path

from .dependency_plan import compatible
from .installer import PluginInstallError

API = "https://api.github.com/repos/Master0701/MediaHub_Plugins/releases/latest"
BASE = "https://github.com/Master0701/MediaHub_Plugins/releases/download/"
PREFIXES = {
    "mediahub.python_runtime": "MediaHub_PythonRuntime_v",
    "mediahub.speech_to_text": "MediaHub_Speech-to-Text_v",
    "mediahub.interaktions_ki": "MediaHub_Interaktions-KI_v",
}
MAX_PACKAGE = 16 * 1024 * 1024


class _ReleaseRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urllib.parse.urlsplit(newurl)
        if (
            target.scheme != "https"
            or target.hostname not in {
                "api.github.com", "github.com", "release-assets.githubusercontent.com",
                "objects.githubusercontent.com",
            }
            or target.username or target.password
            or target.port not in (None, 443)
        ):
            raise PluginInstallError("Unzulaessige Weiterleitung beim Plugin-Download.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class ReleaseDependencies:
    def __init__(self, directory: Path):
        self.directory = directory
        self.release = None

    def _read(self, url: str, limit: int) -> bytes:
        request = urllib.request.Request(
            url, headers={
                "User-Agent": "MediaHub-Compute-Node",
                "Accept": (
                    "application/vnd.github+json" if url == API else "application/octet-stream"
                ),
            }
        )
        opener = urllib.request.build_opener(_ReleaseRedirect())
        with opener.open(request, timeout=30) as response:
            data = response.read(limit + 1)
        if len(data) > limit:
            raise PluginInstallError("Plugin-Release-Datei zu gross.")
        return data

    def _asset(self, name: str, limit: int) -> bytes:
        matches = [a for a in self.release["assets"] if a.get("name") == name]
        if len(matches) != 1:
            raise PluginInstallError(f"Release-Datei fehlt oder ist mehrdeutig: {name}")
        asset = matches[0]
        url = BASE + self.release["tag_name"] + "/" + name
        size = asset.get("size")
        digest = asset.get("digest")
        if (
            asset.get("browser_download_url") != url
            or type(size) is not int or not 0 < size <= limit
            or not isinstance(digest, str)
            or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest)
        ):
            raise PluginInstallError(f"Ungueltige Release-Metadaten: {name}")
        data = self._read(url, size)
        if len(data) != size or "sha256:" + hashlib.sha256(data).hexdigest() != digest:
            raise PluginInstallError(f"SHA256 oder Groesse stimmt nicht: {name}")
        return data

    def fetch(self, key: str, minimum: str) -> Path | None:
        prefix = PREFIXES.get(key)
        if prefix is None or os.environ.get("MEDIAHUB_OFFLINE_ASSET_MANIFEST"):
            return None
        try:
            if self.release is None:
                release = json.loads(self._read(API, 4 * 1024 * 1024))
                if (
                    not isinstance(release, dict)
                    or release.get("draft") is not False
                    or release.get("prerelease") is not False
                    or not re.fullmatch(r"v[0-9]+(?:\.[0-9]+)*", str(release.get("tag_name")))
                    or not isinstance(release.get("assets"), list)
                    or not all(isinstance(a, dict) for a in release["assets"])
                ):
                    raise PluginInstallError("Kein gueltiges offizielles Plugin-Release.")
                self.release = release
            candidates = []
            for asset in self.release["assets"]:
                name = asset.get("name")
                if not isinstance(name, str):
                    continue
                match = re.fullmatch(re.escape(prefix) + r"([0-9]+(?:\.[0-9]+)*)\.mhaiplugin", name)
                if match and compatible(match[1], minimum):
                    candidates.append(name)
            if len(candidates) != 1:
                raise PluginInstallError(f"Kein eindeutiges Release-Paket fuer {key} >= {minimum}.")
            name = candidates[0]
            checksum = self._asset(name + ".sha256", 4096).decode("utf-8-sig").strip()
            data = self._asset(name, MAX_PACKAGE)
            parts = checksum.split()
            if (
                len(parts) != 2 or parts[1].lstrip("*") != name
                or parts[0].lower() != hashlib.sha256(data).hexdigest()
            ):
                raise PluginInstallError(f"SHA256-Datei passt nicht zu {name}.")
            self.directory.mkdir(parents=True, exist_ok=True)
            target = self.directory / name
            target.write_bytes(data)
            return target
        except (OSError, ValueError) as exc:
            raise PluginInstallError(
                f"Abhaengigkeit {key} konnte nicht geladen werden: {exc}"
            ) from exc
