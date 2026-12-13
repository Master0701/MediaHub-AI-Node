"""Local-only asset source for MediaHub installers. No network fallback.

This is a candidate library, not installed into the production Node yet.
The asset manifest must be generated/reviewed by MediaHub Tools, not by an
installer attempting to fetch dependencies.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import zipfile
from pathlib import Path
from urllib.parse import urlsplit


class LocalAssetError(RuntimeError):
    pass


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def plain(path: Path) -> Path:
    path = Path(os.path.abspath(path))
    for p in (path, *path.parents):
        st = p.lstat()
        if stat.S_ISLNK(st.st_mode) or getattr(st, "st_file_attributes", 0) & 0x400:
            raise LocalAssetError(f"Linked path refused: {p}")
    return path


def checked_file(root: Path, row: dict) -> Path:
    raw = row["path"]
    p = Path(raw)
    if p.is_absolute() or p.drive or ".." in p.parts or not p.parts:
        raise LocalAssetError(f"Invalid asset path: {raw}")
    f = plain(root / p)
    if (
        not f.is_relative_to(root)
        or not f.is_file()
        or f.stat().st_size != row["bytes"]
        or row["bytes"] <= 0
    ):
        raise LocalAssetError(f"Missing/invalid local asset: {raw}")
    if digest(f) != row["sha256"].lower():
        raise LocalAssetError(f"SHA256 mismatch: {raw}")
    return f


class LocalAssets:
    def __init__(self, manifest: Path):
        manifest = plain(manifest)
        self.root = manifest.parent
        self.doc = json.loads(manifest.read_text(encoding="utf-8-sig"))
        if self.doc.get("schema") != 1 or self.doc.get("policy") != "local-only":
            raise LocalAssetError("Unsupported local asset manifest")
        self.urls = {}
        self.models = {}
        for row in self.doc.get("assets", []):
            url = row.get("url")
            if url:
                if urlsplit(url).scheme != "https" or url in self.urls:
                    raise LocalAssetError(f"Invalid/duplicate URL: {url}")
                self.urls[url] = row
            model = row.get("model")
            if model:
                if model in self.models:
                    raise LocalAssetError(f"Duplicate model: {model}")
                self.models[model] = row

    @classmethod
    def from_env(cls):
        name = os.environ.get("MEDIAHUB_OFFLINE_ASSET_MANIFEST")
        if not name:
            raise LocalAssetError(
                "No verified local asset catalog configured; no external download permitted"
            )
        return cls(Path(name))

    def for_url(self, url):
        if not isinstance(url, str):
            url = url.full_url
        if url not in self.urls:
            raise LocalAssetError(f"Local asset not supplied: {url}")
        return checked_file(self.root, self.urls[url])

    def retrieve(self, url, filename):
        source = self.for_url(url)
        target = Path(filename)
        # Original downloader may have created an empty temporary file.
        # Do not overwrite a nonempty file.
        if target.exists() and (target.is_symlink() or target.stat().st_size):
            raise LocalAssetError(f"Destination already contains data: {target}")
        with source.open("rb") as a, target.open("wb" if target.exists() else "xb") as b:
            shutil.copyfileobj(a, b, 1024 * 1024)
        return str(target), None

    def open(self, url):
        source = self.for_url(url)
        target_url = url if isinstance(url, str) else url.full_url

        # Provide the minimal response API used by the legacy tool installer.
        class LocalResponse:
            def __init__(self):
                self.handle = source.open("rb")
                self.headers = {"Content-Length": str(source.stat().st_size)}
                self.status = 200

            def geturl(self):
                return target_url

            def read(self, *args):
                return self.handle.read(*args)

            def __enter__(self):
                return self

            def __exit__(self, *args):
                self.handle.close()

            def close(self):
                self.handle.close()

        return LocalResponse()

    def extract_model(self, repository, destination):
        if repository not in self.models:
            raise LocalAssetError(f"Local model archive missing: {repository}")
        source = checked_file(self.root, self.models[repository])
        dst = Path(destination)
        if dst.exists():
            raise LocalAssetError(f"Model staging exists: {dst}")
        dst.mkdir(parents=True, exist_ok=False)
        try:
            with zipfile.ZipFile(source) as z:
                seen = set()
                for member in z.infolist():
                    name = member.filename.replace("\\", "/")
                    rel = Path(name)
                    if (
                        rel.is_absolute()
                        or rel.drive
                        or ".." in rel.parts
                        or not rel.parts
                        or ":" in name
                        or name.casefold() in seen
                        or stat.S_ISLNK(member.external_attr >> 16)
                    ):
                        raise LocalAssetError(f"Invalid model archive entry: {name}")
                    seen.add(name.casefold())
                z.extractall(dst)
        except BaseException:
            shutil.rmtree(dst, ignore_errors=True)
            raise
        return dst

    def pip_arguments(self, profile):
        rows = self.doc.get("wheelhouses", {}).get(profile)
        if not isinstance(rows, list) or not rows:
            raise LocalAssetError(f"Local wheelhouse missing: {profile}")
        files = [checked_file(self.root, row) for row in rows]
        if any(f.suffix.lower() != ".whl" for f in files):
            raise LocalAssetError("Wheelhouse contains non-wheel entries")
        directories = set(f.parent for f in files)
        if len(directories) != 1:
            raise LocalAssetError("Expected exactly one wheelhouse per profile")
        directory = next(iter(directories))
        if set(directory.iterdir()) != set(files):
            raise LocalAssetError("Unlisted files in wheelhouse; no unreviewed packages allowed")
        return [
            "--no-index",
            "--no-cache-dir",
            "--only-binary=:all:",
            "--find-links",
            str(directory),
        ]


def retrieve_asset(url, filename, *args, **kwargs):
    if args or kwargs:
        raise LocalAssetError("Unsupported local asset retrieval parameters")
    return LocalAssets.from_env().retrieve(url, filename)


def open_asset(url, *args, **kwargs):
    if args or set(kwargs) - {"timeout"}:
        raise LocalAssetError("Unsupported local asset request parameters")
    return LocalAssets.from_env().open(url)
