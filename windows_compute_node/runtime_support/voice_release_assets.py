"""Versioned Voice assets, using the existing managed tool cache and exact pins.

ASSETS was matched against published GitHub asset names, sizes and SHA256
on 2026-12-13. Technical availability does not establish redistribution rights.
"""

from __future__ import annotations

import hashlib
import os
import stat
import tempfile
import zipfile
from contextlib import contextmanager
from pathlib import Path

from . import voice_models as models
from . import voice_runtime as runtime
from . import voice_tool_download as download

VERSION = "0.1.0"
ASSETS = {
    "voice-piper": {
        "id": "voice-piper",
        "asset": "MediaHub_Voice_piper_CPython312_win_amd64_v0.1.0.zip",
        "kind": "runtime",
        "bytes": 68422431,
        "sha256": "03e1a9fe64751add55f6077b358be2ea325fa3d0734c0559cace7aac49ce4773",
        "download_url": "https://github.com/Master0701/MediaHub_Tools/releases/download/mediahub-tools/MediaHub_Voice_piper_CPython312_win_amd64_v0.1.0.zip",
        "release_ready": True,
        "allow_download": True,
        "rights_review": "PENDING",
    },
    "voice-wake": {
        "id": "voice-wake",
        "asset": "MediaHub_Voice_wake_CPython312_win_amd64_v0.1.0.zip",
        "kind": "runtime",
        "bytes": 78333205,
        "sha256": "31f12f29dbad65e4d8c3c6972b12e594a92cc336ddbf3ebd329529b72e3950bb",
        "download_url": "https://github.com/Master0701/MediaHub_Tools/releases/download/mediahub-tools/MediaHub_Voice_wake_CPython312_win_amd64_v0.1.0.zip",
        "release_ready": True,
        "allow_download": True,
        "rights_review": "PENDING",
    },
    "voice-piper-cuda-addon": {
        "id": "voice-piper-cuda-addon",
        "asset": "MediaHub_Voice_piper_cuda_addon_CPython312_win_amd64_v0.1.0.zip",
        "kind": "runtime",
        "bytes": 1825158893,
        "sha256": "1cdb30e1d28f54f6cf0059df9622ab8088999552f50499e0d610f9a2642d7dbc",
        "download_url": "https://github.com/Master0701/MediaHub_Tools/releases/download/mediahub-tools/MediaHub_Voice_piper_cuda_addon_CPython312_win_amd64_v0.1.0.zip",
        "release_ready": True,
        "allow_download": True,
        "rights_review": "PENDING",
    },
    "jarvis-high": {
        "id": "jarvis-high",
        "asset": "MediaHub_Voice_Model_jarvis-high_v0.1.0.zip",
        "kind": "model",
        "bytes": 113809751,
        "sha256": "525f42890bbd439a56446a52e6ea9373df96f6b5e212b4d8a0e3d43163ebf8e4",
        "download_url": "https://github.com/Master0701/MediaHub_Tools/releases/download/mediahub-tools/MediaHub_Voice_Model_jarvis-high_v0.1.0.zip",
        "release_ready": True,
        "allow_download": True,
        "rights_review": "PENDING",
        "model_keys": ["piper/tts/jarvis-high/model.onnx", "piper/tts/jarvis-high/config.json"],
    },
    "jarvis-medium": {
        "id": "jarvis-medium",
        "asset": "MediaHub_Voice_Model_jarvis-medium_v0.1.0.zip",
        "kind": "model",
        "bytes": 63131628,
        "sha256": "c98afc4e9277b89fa1603e9d9d05495273e2141752bcd676173a4809f949437b",
        "download_url": "https://github.com/Master0701/MediaHub_Tools/releases/download/mediahub-tools/MediaHub_Voice_Model_jarvis-medium_v0.1.0.zip",
        "release_ready": True,
        "allow_download": True,
        "rights_review": "PENDING",
        "model_keys": ["piper/tts/jarvis-medium/model.onnx", "piper/tts/jarvis-medium/config.json"],
    },
    "wake-feature-models": {
        "id": "wake-feature-models",
        "asset": "MediaHub_Voice_Model_wake-feature-models_v0.1.0.zip",
        "kind": "model",
        "bytes": 2416103,
        "sha256": "c86916d512a77aed4c409e5a90ef4fc53257d4bd56b63047ab462ec679bc6090",
        "download_url": "https://github.com/Master0701/MediaHub_Tools/releases/download/mediahub-tools/MediaHub_Voice_Model_wake-feature-models_v0.1.0.zip",
        "release_ready": True,
        "allow_download": True,
        "rights_review": "PENDING",
        "model_keys": ["wake/embedding_model.onnx", "wake/melspectrogram.onnx"],
    },
    "hey-jarvis": {
        "id": "hey-jarvis",
        "asset": "MediaHub_Voice_Model_hey-jarvis_v0.1.0.zip",
        "kind": "model",
        "bytes": 1272371,
        "sha256": "d69d99d5cd0c600eaa454cbb1311cb12cf86ee73f7d053e02654b70719c5e80c",
        "download_url": "https://github.com/Master0701/MediaHub_Tools/releases/download/mediahub-tools/MediaHub_Voice_Model_hey-jarvis_v0.1.0.zip",
        "release_ready": True,
        "allow_download": True,
        "rights_review": "PENDING",
        "model_keys": ["wake/hey_jarvis_v0.1.onnx"],
    },
    "voice-piper-source": {
        "id": "voice-piper-source",
        "asset": "MediaHub_Voice_Piper_Source_v0.1.0.zip",
        "kind": "source",
        "bytes": 43636868,
        "sha256": "72332f34eb52106f58fef9214acd80ec78220abb78b8f139f44c38c32240bd92",
        "download_url": "https://github.com/Master0701/MediaHub_Tools/releases/download/mediahub-tools/MediaHub_Voice_Piper_Source_v0.1.0.zip",
        "release_ready": True,
        "allow_download": True,
        "rights_review": "PENDING",
    },
    "voice-license-information": {
        "id": "voice-license-information",
        "asset": "MediaHub_Voice_License_Information_v0.1.0.zip",
        "kind": "license",
        "bytes": 291430,
        "sha256": "fe672de71d7fe70b7f0847f7100eb926760dc0de18afd36fd3e34e85415ef67a",
        "download_url": "https://github.com/Master0701/MediaHub_Tools/releases/download/mediahub-tools/MediaHub_Voice_License_Information_v0.1.0.zip",
        "release_ready": True,
        "allow_download": True,
        "rights_review": "PENDING",
    },
}
RELEASE_SCOPE = "release_managed_noncommercial"
RELEASE_ACK = "voice_model_terms_noncommercial_accepted"


def asset(id_):
    return ASSETS[id_]


def runtime_specs(scope=RELEASE_SCOPE):
    if scope != RELEASE_SCOPE:
        return runtime.ARCHIVES
    return {
        kind: {
            **runtime.ARCHIVES[kind],
            "bytes": asset(id_)["bytes"],
            "sha256": asset(id_)["sha256"],
        }
        for kind, id_ in (("piper", "voice-piper"), ("wake", "voice-wake"))
    }


def required(*, cuda=False):
    if type(cuda) is not bool:
        raise ValueError("CPU/CUDA selection required")
    ids = [
        "voice-piper",
        "voice-wake",
        "jarvis-high",
        "jarvis-medium",
        "wake-feature-models",
        "hey-jarvis",
        "voice-piper-source",
        "voice-license-information",
    ]
    if cuda:
        ids.append("voice-piper-cuda-addon")
    return ids


def public_ready(*, cuda=False):
    return all(
        asset(i).get("release_ready") is True and asset(i).get("allow_download") is True
        for i in required(cuda=cuda)
    )


def plan(*, cuda=False):
    rows = [dict(asset(i)) for i in required(cuda=cuda)]
    return {
        "version": VERSION,
        "packages": rows,
        "package_bytes": sum(x["bytes"] for x in rows),
        "requires_confirmation": True,
        "requires_stopped_node": True,
        "public_download_ready": public_ready(cuda=cuda),
        "model_license_notice": 'Jarvis: CC BY-NC-SA 4.0; Wake models: separat'
        'e original terms. No commercial use approval.',
        "requires_model_terms_acceptance": True,
        "rights_review_pending": [r["id"] for r in rows if r.get("rights_review") != "APPROVED"],
        "blocked_reasons": [] if public_ready(cuda=cuda) else ["runtime_publication_pending"],
    }


def _spec(row):
    return {
        "package_name": row["asset"],
        "package_bytes": row["bytes"],
        "package_sha256": row["sha256"],
        "planned_download_url": row["download_url"],
    }


def _check(p, row):
    p = runtime._plain(Path(p))
    if not download._verify(p, _spec(row)):
        raise ValueError("Voice release asset size or hash mismatch: " + row["asset"])
    return p


def _extract_members(archive, expected, scratch, *, metadata):
    """Only pinned file names, hashes and lengths, no extractall or links."""
    with zipfile.ZipFile(archive) as z:
        items = z.infolist()
        names = set(expected) | set(metadata)
        if len(items) != len(names) or {i.filename for i in items} != names:
            raise ValueError("Unexpected Voice release archive contents")
        if any(
            i.is_dir()
            or i.flag_bits & 1
            or stat.S_IFMT(i.external_attr >> 16) not in (0, stat.S_IFREG)
            for i in items
        ):
            raise ValueError("Invalid Voice release archive member")
        result = {}
        for name, row in expected.items():
            # Names come from the compiled wheel and model pins only.
            if any(x in ("", ".", "..") for x in name.split("/")) or "\\" in name or ":" in name:
                raise ValueError("Unsafe Voice release archive path")
            info = z.getinfo(name)
            if info.file_size != row["bytes"]:
                raise ValueError("Voice release member length mismatch: " + name)
            dest = runtime._plain(scratch / name, missing=True)
            dest.parent.mkdir(parents=True, exist_ok=True)
            h = hashlib.sha256()
            count = 0
            with z.open(info) as src, dest.open("xb") as dst:
                while chunk := src.read(1024 * 1024):
                    count += len(chunk)
                    if count > row["bytes"]:
                        raise ValueError("Voice release member exceeds pin")
                    h.update(chunk)
                    dst.write(chunk)
            if count != row["bytes"] or h.hexdigest() != row["sha256"]:
                raise ValueError("Voice release member hash mismatch: " + name)
            result[name] = dest
        return result


@contextmanager
def inputs(base, *, confirmed=False, license_ack=None, cuda=False, local_folder=None):
    """Existing, exact local assets OR verified published GitHub assets; never a fallback.

    local_folder is a trusted local caller option, not an HTTP parameter. It
    does not establish a right to redistribute. No cache in the user's home.
    """
    if confirmed is not True or license_ack != RELEASE_ACK:
        raise ValueError("Explicit Voice installation and model terms acceptance required")
    ids = required(cuda=cuda)
    if local_folder is None and not public_ready(cuda=cuda):
        raise ValueError("Public Voice assets not available; no download attempted")
    if os.name != "nt":
        raise ValueError("Windows Compute Node only")
    base = runtime._plain(Path(base))
    cache = runtime._plain(base / "voice_release_assets" / VERSION, missing=True)
    cache.mkdir(parents=True, exist_ok=True)
    paths = {}
    for id_ in ids:
        row = asset(id_)
        if local_folder is not None:
            paths[id_] = _check(runtime._plain(Path(local_folder)) / row["asset"], row)
        else:
            paths[id_] = _check(download._transfer_verified(_spec(row), cache, download._open), row)
    # The source and licence archives are checked and retained in the cache,
    # not installed into a Python environment.
    with tempfile.TemporaryDirectory(prefix=".voice-inputs-", dir=cache) as tmp:
        scratch = Path(tmp)
        expected = models.selected_assets()
        sources = {}
        for id_ in ("jarvis-high", "jarvis-medium", "wake-feature-models", "hey-jarvis"):
            keys = asset(id_)["model_keys"]
            found = _extract_members(
                paths[id_],
                {k: expected[k] for k in keys},
                scratch,
                metadata={"model-manifest.json"},
            )
            sources.update(found)
        if set(sources) != set(expected):
            raise ValueError("Voice model groups incomplete")
        cuda_wheels = None
        if cuda:
            found = _extract_members(
                paths["voice-piper-cuda-addon"],
                {"wheels/" + w["filename"]: w for w in runtime.CUDA_WHEELS},
                scratch,
                metadata={"README.txt", "wheel_manifest.json"},
            )
            cuda_wheels = {k.split("/")[1]: v for k, v in found.items()}
        yield {
            "archives": {"piper": paths["voice-piper"], "wake": paths["voice-wake"]},
            "sources": sources,
            "cuda_wheels": cuda_wheels,
        }
