"""Private DEV model storage. No network, activation or redistribution approval."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

from .voice_runtime import _plain

ASSETS = [
    {
        "kind": "piper",
        "path": "tts/jarvis-high/model.onnx",
        "source": "https://huggingface.co/ufozone/piper-de_DE-jarvis-high/resolve/61f75d450b256556ae48f0d7b5b2faa43ccfe93e/model.onnx",
        "sha256": "48a2a52159cf285addde3a316da1633dcf8e10075468b45543945a3278ad2233",
        "bytes": 113800453,
        "declared_license": "CC-BY-NC-SA-4.0",
        "hash_origin": "upstream_sha256",
    },
    {
        "kind": "piper",
        "path": "tts/jarvis-high/config.json",
        "source": "https://huggingface.co/ufozone/piper-de_DE-jarvis-high/resolve/61f75d450b256556ae48f0d7b5b2faa43ccfe93e/config.json",
        "sha256": "612000f3db0317bc9040a59be25a0e02df85e2fc79b880ae5bbbcc46ab967feb",
        "bytes": 7650,
        "declared_license": "CC-BY-NC-SA-4.0",
        "hash_origin": "previous_git_blob_check",
    },
    {
        "kind": "piper",
        "path": "tts/jarvis-medium/model.onnx",
        "source": "https://huggingface.co/ufozone/piper-de_DE-jarvis-medium/resolve/73dc3f53340f644e9db765e237bc061930779553/model.onnx",
        "sha256": "e85ba11fefe3e75f378838ae296d094ae19a957cf7301c02ae8397a833903a26",
        "bytes": 63122309,
        "declared_license": "CC-BY-NC-SA-4.0",
        "hash_origin": "upstream_sha256",
    },
    {
        "kind": "piper",
        "path": "tts/jarvis-medium/config.json",
        "source": "https://huggingface.co/ufozone/piper-de_DE-jarvis-medium/resolve/73dc3f53340f644e9db765e237bc061930779553/config.json",
        "sha256": "08aae63047b948527cd378ebbd2bddc108e8c2a094aad5b8545fade7bd81350b",
        "bytes": 7652,
        "declared_license": "CC-BY-NC-SA-4.0",
        "hash_origin": "previous_git_blob_check",
    },
    {
        "kind": "wake",
        "path": "embedding_model.onnx",
        "source": "https://github.com/dscripka/openWakeWord/releases/download/v0.5.1/embedding_model.onnx",
        "sha256": "70d164290c1d095d1d4ee149bc5e00543250a7316b59f31d056cff7bd3075c1f",
        "bytes": 1326578,
        "declared_license": "review_required",
        "hash_origin": "previous_DEV_download",
    },
    {
        "kind": "wake",
        "path": "melspectrogram.onnx",
        "source": "https://github.com/dscripka/openWakeWord/releases/download/v0.5.1/melspectrogram.onnx",
        "sha256": "ba2b0e0f8b7b875369a2c89cb13360ff53bac436f2895cced9f479fa65eb176f",
        "bytes": 1087958,
        "declared_license": "review_required",
        "hash_origin": "previous_DEV_download",
    },
    {
        "kind": "wake",
        "path": "hey_jarvis_v0.1.onnx",
        "source": "https://github.com/dscripka/openWakeWord/releases/download/v0.5.1/hey_jarvis_v0.1.onnx",
        "sha256": "94a13cfe60075b132f6a472e7e462e8123ee70861bc3fb58434a73712ee0d2cb",
        "bytes": 1271370,
        "declared_license": "review_required",
        "hash_origin": "previous_DEV_download",
    },
]
ACK = "private_noncommercial_dev_only"
RELEASE_SCOPE = "release_managed_noncommercial"
SCOPES = (ACK, RELEASE_SCOPE)


def _key(spec):
    return spec["kind"] + "/" + spec["path"]


def _verify(path, spec):
    if not path.is_file() or path.stat().st_size != spec["bytes"]:
        raise ValueError("Model missing or size mismatch: " + _key(spec))
    with path.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != spec["sha256"]:
            raise ValueError("Model SHA256 mismatch: " + _key(spec))


def _mkdir(path, created):
    if path.exists():
        if not _plain(path).is_dir():
            raise ValueError("Model directory invalid")
        return
    _mkdir(path.parent, created)
    path.mkdir()
    created.append(path)


def _receipt(path, expected, scope=ACK):
    if not path.exists():
        return None
    if not _plain(path).is_file() or path.stat().st_size > 32768:
        raise ValueError("Invalid model receipt")
    doc = json.loads(path.read_text(encoding="utf-8"))
    if (
        not isinstance(doc, dict)
        or set(doc) != {"schema", "scope", "redistribution_approved", "assets"}
        or doc["schema"] != 1
        or doc["scope"] != scope
        or doc["redistribution_approved"] is not False
    ):
        raise ValueError("Unknown model receipt")
    rows = doc["assets"]
    if not isinstance(rows, dict) or set(rows) != set(expected):
        raise ValueError("Unknown receipt asset set")
    for key, spec in expected.items():
        row = rows[key]
        if (
            not isinstance(row, dict)
            or set(row) != {"sha256", "bytes", "created_by_installer"}
            or row["sha256"] != spec["sha256"]
            or row["bytes"] != spec["bytes"]
            or type(row["created_by_installer"]) is not bool
        ):
            raise ValueError("Unknown receipt asset: " + key)
    return doc


GROUPS = ("jarvis-high", "jarvis-medium", "wake")


def selected_assets(groups=None):
    if groups is None:
        # Preserve the full-bundle contract; explicit selection is opt-in.
        return {_key(x): x for x in ASSETS}
    if (
        not isinstance(groups, (list, tuple))
        or not groups
        or any(type(g) is not str or g not in GROUPS for g in groups)
        or len(set(groups)) != len(groups)
    ):
        raise ValueError("Unknown or duplicate model group")
    return {
        _key(x): x
        for x in ASSETS
        if ("wake" if x["kind"] == "wake" else x["path"].split("/")[1]) in groups
    }


def receipt_selection(path):
    # First identify the subset, then validate the entire receipt against pins.
    if not _plain(path, missing=True).exists():
        return None, {}
    if not path.is_file() or path.stat().st_size > 32768:
        raise ValueError("Invalid model receipt")
    raw = json.loads(path.read_text(encoding="utf-8"))
    scope = raw.get("scope") if isinstance(raw, dict) else None
    if scope not in SCOPES:
        raise ValueError("Unknown model receipt scope")
    keys = (
        set(raw.get("assets", {}))
        if isinstance(raw, dict) and isinstance(raw.get("assets"), dict)
        else set()
    )
    full = selected_assets()
    if keys == set(full):
        return _receipt(path, full, scope), full
    groups = [
        g for g in GROUPS if selected_assets([g]) and set(selected_assets([g])).issubset(keys)
    ]
    expected = selected_assets(groups)
    if set(expected) != keys:
        raise ValueError("Incomplete model group")
    return _receipt(path, expected, scope), expected


def prepare_dev(base, sources, *, approved=False, license_ack=None, groups=None):
    if approved is not True or license_ack != ACK:
        raise ValueError("Explicit private noncommercial model acknowledgement required")
    return _prepare_models(base, sources, groups=groups, scope=ACK)


def prepare_release(base, sources, *, approved=False, license_ack=None, groups=None):
    from .voice_release_assets import RELEASE_ACK

    if approved is not True or license_ack != RELEASE_ACK:
        raise ValueError("Explicit Voice installation and model terms acceptance required")
    return _prepare_models(base, sources, groups=groups, scope=RELEASE_SCOPE)


def _prepare_models(base, sources, *, groups=None, scope=ACK):
    """Store exact pinned local assets in an inactive private model store.

    Source links from previous DEV tests are resolved read-only. Destination links
    are forbidden. Matching existing files are reused but never claimed as owned.
    Caller must keep Node stopped. No deletion of pre-existing files, no downloads.
    """
    expected = selected_assets(groups)
    if not isinstance(sources, dict) or not set(sources).issubset(expected):
        raise ValueError("Unknown model source key")
    base = _plain(base, missing=True)
    if not base.is_dir():
        raise ValueError("Dedicated local base directory must exist")
    root = _plain(base / "voice_managed_models", missing=True)
    root.mkdir(exist_ok=True)
    lock = root / ".model-install.lock"
    with lock.open("x", encoding="ascii") as f:
        f.write("private DEV model installation\n")
    created_files = []
    created_dirs = []
    rows = []
    try:
        receipt = root / "model_receipt.json"
        old = _receipt(receipt, expected, scope)
        plan = []
        # Verify every input and existing target before changing any model file.
        for key, spec in expected.items():
            target = _plain(root.joinpath(*key.split("/")), missing=True)
            if target.exists():
                _verify(target, spec)
                plan.append((key, spec, target, None))
            else:
                if old is not None:
                    raise ValueError("Previously recorded model missing: " + key)
                if key not in sources:
                    raise ValueError("Local model source missing: " + key)
                source = _plain(Path(sources[key]).resolve(strict=True))
                _verify(source, spec)
                plan.append((key, spec, target, source))
        for key, spec, target, source in plan:
            if source is not None:
                _mkdir(target.parent, created_dirs)
                with source.open("rb") as src, target.open("xb") as dst:
                    created_files.append(target)
                    shutil.copyfileobj(src, dst)
                _verify(target, spec)
            owned = (
                old["assets"][key]["created_by_installer"]
                if old is not None
                else source is not None
            )
            rows.append(
                {
                    **spec,
                    "target": str(target),
                    "reused": source is None,
                    "created_by_installer": owned,
                }
            )
        if old is None:
            doc = {
                "schema": 1,
                "scope": scope,
                "redistribution_approved": False,
                "assets": {
                    _key(x): {
                        "sha256": x["sha256"],
                        "bytes": x["bytes"],
                        "created_by_installer": x["created_by_installer"],
                    }
                    for x in rows
                },
            }
            with receipt.open("x", encoding="utf-8") as f:
                created_files.append(receipt)
                json.dump(doc, f, indent=2)
        return {
            "scope": scope,
            "models_verified": True,
            "activation_ready": False,
            "production_ready": False,
            "redistribution_approved": False,
            "receipt": str(receipt),
            "assets": rows,
        }
    except BaseException:
        for path in reversed(created_files):
            _plain(path).unlink()
        for folder in reversed(created_dirs):
            _plain(folder).rmdir()
        raise
    finally:
        lock.unlink()
