"""Regular Voice code registration using already verified managed Voice stores.

This module does not download assets, grant redistribution rights, change a
binding or start a microphone. The existing maintenance path owns the stores.
"""

from __future__ import annotations

import json
import os
import re
import stat
import zipfile
from pathlib import Path

from . import voice_lifecycle as life
from . import voice_models as models
from . import voice_runtime as runtime

PLUGIN = "mediahub.voice_assistant"
VERSION = "0.1.1"
DEPENDENCIES = {
    "mediahub.python_runtime": "0.1.4",
    "mediahub.speech_to_text": "0.1.4",
    "mediahub.interaktions_ki": "0.1.17",
}
# Keep regular v0.1.0 valid for maintenance/removal of an installed package.
_RELEASE_DEPENDENCIES = {
    "0.1.0": {**DEPENDENCIES, "mediahub.interaktions_ki": "0.1.16"},
    VERSION: DEPENDENCIES,
}
TOP_FILES = {
    "plugin.json",
    "plugin.py",
    "README.md",
    "CHANGELOG.md",
    "LICENSE",
    "LICENSE.md",
    "THIRD_PARTY_LICENSES.md",
    "requirements.txt",
}
REQUIRED_FILES = {
    "plugin.json",
    "plugin.py",
    "README.md",
    "CHANGELOG.md",
    "THIRD_PARTY_LICENSES.md",
    "requirements.txt",
    "mediahub_voice_core/__init__.py",
}


def validate_manifest(doc):
    deps = doc.get("dependencies")
    cfg = doc.get("runtime")
    version = doc.get("version")
    expected = _RELEASE_DEPENDENCIES.get(version) if isinstance(version, str) else None
    if (
        doc.get("id") != PLUGIN
        or expected is None
        or doc.get("package_stage") != "release"
        or doc.get("entrypoint") != "plugin:MediaHubVoiceAssistantPlugin"
        or doc.get("targets") != ["windows_compute"]
        or doc.get("platforms") != ["windows-amd64"]
        or doc.get("enabled_by_default") is not False
        or not isinstance(deps, list)
        or len(deps) != len(expected)
        or any(not isinstance(d, dict) or d.get("targets") != ["windows_compute"] for d in deps)
        or {d.get("id"): d.get("minimum_version") for d in deps} != expected
        or not isinstance(cfg, dict)
        or cfg.get("isolated") is not True
        or cfg.get("installation_managed") is not True
        or cfg.get("dependencies") != []
        or cfg.get("models_bundled") is not False
    ):
        raise ValueError("Kein unterstuetztes regulaeres Voice-Assistant-Paket.")
    return doc


def validate_archive(package):
    """Reject non-code members and unsafe Windows paths before generic extraction."""
    package = runtime._plain(Path(package))
    if not package.is_file() or package.stat().st_size > 16 * 1024 * 1024:
        raise ValueError("Voice-Plugin-Paketgroesse ungueltig.")
    seen = set()
    total = 0
    reserved = {
        "CON",
        "NUL",
        "AUX",
        "PRN",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
    with zipfile.ZipFile(package) as archive:
        for item in archive.infolist():
            parts = item.filename.split("/")
            if (
                len(parts) < 2
                or parts[0] != PLUGIN
                or item.is_dir()
                or stat.S_IFMT(item.external_attr >> 16) not in (0, stat.S_IFREG)
                or any(
                    not p
                    or p in (".", "..")
                    or p[-1] in " ."
                    or any(ord(c) < 32 or c in '\\:< >"|?*' for c in p)
                    or p.split(".")[0].upper() in reserved
                    for p in parts
                )
            ):
                raise ValueError("Unsicherer Voice-Paketpfad: " + item.filename)
            rel = "/".join(parts[1:])
            if not (
                rel in TOP_FILES
                or (
                    len(parts) == 3
                    and parts[1] == "mediahub_voice_core"
                    and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*\.py", parts[2])
                )
            ):
                raise ValueError("Nicht regulaerer Voice-Paketinhalt: " + rel)
            key = rel.casefold()
            total += item.file_size
            if key in seen or len(seen) >= 128 or total > 16 * 1024 * 1024:
                raise ValueError("Doppelter oder zu grosser Voice-Paketinhalt.")
            seen.add(key)
        if not {name.casefold() for name in REQUIRED_FILES}.issubset(seen):
            raise ValueError("Voice-Paket unvollstaendig.")
        validate_manifest(json.loads(archive.read(PLUGIN + "/plugin.json").decode("utf-8-sig")))
        if archive.testzip() is not None:
            raise ValueError("Voice-Paket CRC fehlerhaft.")


def require_prepared(base, *, health=False):
    """Use exact existing ownership and pinned model/runtime receipts.

    This is not a new provisioning operation and does not infer a licence grant.
    The active marker selects a managed store; it does not activate capture.
    """
    base = life._base(base)
    if any(
        os.path.lexists(base / name) for name in ("voice_reviewed_runtime", "voice_assets.json")
    ):
        raise ValueError("Alte Voice-DEV-Ablage vorhanden; keine automatische Uebernahme.")
    if any(
        os.path.lexists(p)
        for p in (
            base / ".voice-managed.lock",
            base / ".voice-local-maintenance.lock",
            base / life.RUNTIME / ".voice-runtime-install.lock",
            base / life.MODELS / ".model-install.lock",
        )
    ):
        raise ValueError("Voice-Runtime-Wartung aktiv.")
    doc = life._read(base)
    if (
        doc is None
        or life.OWNER not in doc["owners"]
        or not life._active(base)
        or doc["snapshots"][life.RUNTIME] is None
        or doc["snapshots"][life.MODELS] is None
    ):
        raise ValueError("Verifizierte verwaltete Voice-Runtime und Modellfreigabe fehlen.")
    managed = runtime._plain(base / "private_python" / life.PYTHON_FOLDER / "python.exe")
    if not managed.is_file():
        raise ValueError("Gemeinsame Python-Runtime fehlt.")
    scope = doc["scope"]
    if json.loads(runtime._plain(base / life.ACTIVE).read_text(encoding="utf-8")) != {
        **life.ACTIVE_DOC,
        "scope": scope,
    }:
        raise ValueError("Voice activation scope mismatch")
    specs = life._runtime_specs(scope)
    for kind, spec in specs.items():
        folder = runtime._plain(base / life.RUNTIME / kind)
        receipt = runtime._plain(folder / "runtime_receipt.json")
        if (
            receipt.stat().st_size > 8192
            or json.loads(receipt.read_text(encoding="utf-8"))
            != runtime._marker(kind, managed, spec, life._runtime_scope(scope))
            or not runtime._plain(folder / "venv" / "Scripts" / "python.exe").is_file()
        ):
            raise ValueError("Voice-Runtime-Nachweis ungueltig: " + kind)
    receipt, selected = models.receipt_selection(base / life.MODELS / "model_receipt.json")
    groups = set()
    for key in selected:
        kind, path = key.split("/", 1)
        groups.add("wake" if kind == "wake" else path.split("/")[1])
    if (
        receipt is None
        or receipt["scope"] != scope
        or "wake" not in groups
        or not groups.intersection({"jarvis-high", "jarvis-medium"})
    ):
        raise ValueError("Bestaetigte Jarvis- und Wake-Modellgruppe fehlt.")
    for key, spec in selected.items():
        p = runtime._plain(base / life.MODELS / key)
        if not p.is_file() or p.stat().st_size != spec["bytes"]:
            raise ValueError("Voice-Modell fehlt oder ist unvollstaendig: " + key)
    if health:
        if any(
            life._snapshot(base / name) != doc["snapshots"][name]
            for name in (life.RUNTIME, life.MODELS)
        ):
            raise ValueError("Voice-Runtime oder Modellbestand seit der Vorbereitung veraendert.")
        life._verify(base, managed)
    return {
        "ready": True,
        "runtime_retained": True,
        "model_groups": sorted(groups),
        "health_verified": bool(health),
        "scope": scope,
        "redistribution_approved": False,
    }


def prepare_stopped_runtime(
    base, *, approved=False, node_stopped=False, license_ack=None, cuda=False, local_folder=None
):
    """Trusted stopped-node installer entrypoint; no implicit approval."""
    base = life._base(base)
    managed = base / "private_python" / life.PYTHON_FOLDER / "python.exe"
    life.prepare_release(
        base,
        managed,
        approved=approved,
        node_stopped=node_stopped,
        license_ack=license_ack,
        cuda=cuda,
        local_folder=local_folder,
    )
    life.bind_release(
        base, managed, approved=approved, node_stopped=node_stopped, license_ack=license_ack
    )
    return require_prepared(base, health=True)


def local_release_folder(*, cuda=False):
    """Explicit local-process source; never authorizes public distribution."""
    from . import voice_release_assets as release_assets

    value = os.environ.get("MEDIAHUB_LOCAL_VOICE_RELEASE_DIR")
    if not value:
        return None
    if not os.environ.get("MEDIAHUB_OFFLINE_ASSET_MANIFEST"):
        raise ValueError("Local Voice requires the explicit local asset catalog")
    folder = Path(value)
    if not folder.is_absolute():
        raise ValueError("Local Voice source must be absolute")
    for id_ in release_assets.required(cuda=cuda):
        row = release_assets.asset(id_)
        release_assets._check(folder / row["asset"], row)
    return folder


def plan_runtime(base, *, cuda=False):
    from . import voice_release_assets as release_assets

    result = release_assets.plan(cuda=cuda)
    result["local_asset_ready"] = False
    if os.environ.get("MEDIAHUB_LOCAL_VOICE_RELEASE_DIR"):
        try:
            result["local_asset_ready"] = local_release_folder(cuda=cuda) is not None
            if result["local_asset_ready"]:
                result["blocked_reasons"] = []
        except (OSError, ValueError, RuntimeError) as exc:
            result["blocked_reasons"] = ["local_assets_unavailable: " + str(exc)]
    result.update({"ready": False, "requires_prepared_runtime": True, "models_bundled": False})
    try:
        result.update(require_prepared(base))
    except (OSError, ValueError, RuntimeError) as exc:
        result["reason"] = str(exc)
    return result
