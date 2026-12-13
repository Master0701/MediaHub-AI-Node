"""Private test-node package registration. No network/public installation or capture."""

import hashlib
import json
import os
import shutil
import stat
import tempfile
import zipfile
from pathlib import Path

from . import voice_lifecycle as life
from . import voice_models as models
from . import voice_runtime as runtime

PLUGIN = "mediahub.voice_assistant"
RECEIPT = "private_voice_registration.json"
DEPENDENCIES = {
    "mediahub.python_runtime": (0, 1, 3),
    "mediahub.speech_to_text": (0, 1, 3),
    "mediahub.interaktions_ki": (0, 1, 15),
}


def _digest(path):
    with runtime._plain(path).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _manifest(doc):
    catalog = doc.get("catalog", {})
    if (
        doc.get("id") != PLUGIN
        or doc.get("version") != "0.1.0-dev"
        or doc.get("package_stage") != "inspection_only"
        or doc.get("entrypoint") != "plugin:MediaHubVoiceAssistantPlugin"
        or doc.get("enabled_by_default") is not False
        or catalog.get("auto_install") is not False
        or catalog.get("visible") is not False
        or doc.get("targets") != ["windows_compute"]
        or doc.get("platforms") != ["windows-amd64"]
        or {
            x["id"]: tuple(map(int, x["minimum_version"].split(".")))
            for x in doc.get("dependencies", [])
        }
        != DEPENDENCIES
    ):
        raise ValueError("Not the private inspected Voice candidate")


def _dependencies(root):
    for key, minimum in DEPENDENCIES.items():
        p = runtime._plain(root / key / "plugin.json")
        if not p.is_file() or p.stat().st_size > 1024 * 1024:
            raise ValueError("Invalid dependency: " + key)
        doc = json.loads(p.read_text(encoding="utf-8-sig"))
        if doc.get("id") != key or tuple(map(int, doc["version"].split("."))) < minimum:
            raise ValueError("Missing/outdated dependency: " + key)


def _snapshot(folder):
    return {k: v for k, v in life._snapshot(folder).items() if k != RECEIPT}


def _verify_files(folder):
    folder = runtime._plain(folder)
    if folder.name != PLUGIN or folder.parent.name != "plugins":
        raise ValueError("Invalid private plugin path")
    marker = runtime._plain(folder / RECEIPT)
    if marker.stat().st_size > 256 * 1024:
        raise ValueError("Invalid registration receipt")
    doc = json.loads(marker.read_text(encoding="utf-8"))
    if (
        set(doc) != {"schema", "scope", "package_sha256", "files"}
        or doc["schema"] != 1
        or doc["scope"] != models.ACK
        or not isinstance(doc["package_sha256"], str)
        or len(doc["package_sha256"]) != 64
        or doc["files"] != _snapshot(folder)
    ):
        raise ValueError("Private Voice package changed")
    _manifest(json.loads((folder / "plugin.json").read_text(encoding="utf-8-sig")))
    return doc


def verify_registration(folder):
    folder = runtime._plain(folder)
    doc = _verify_files(folder)
    base = folder.parent.parent
    binding = life._read(base)
    if binding is None or PLUGIN not in binding["owners"] or not life._active(base):
        raise ValueError("Private Voice bundle not bound")
    _dependencies(folder.parent)
    return doc


def register_candidate(
    installer,
    package,
    *,
    package_sha256,
    runtime_root,
    managed_python,
    approved=False,
    node_stopped=False,
    license_ack=None,
):
    """Explicit stopped-node install of a verified candidate into a fresh test root.

    Call only from trusted local test orchestration. Existing installations are
    never replaced. Binding must already be prepared and verified by lifecycle.
    """
    if approved is not True or node_stopped is not True or license_ack != models.ACK:
        raise ValueError("Explicit private approval and stopped Node required")
    base = life._base(runtime_root)
    root = runtime._plain(installer.plugin_root)
    if (
        root != base / "plugins"
        or os.path.lexists(base / "voice_reviewed_runtime")
        or os.path.lexists(base / "voice_assets.json")
    ):
        raise ValueError("Only a dedicated test runtime without legacy Voice assets is allowed")
    target = runtime._plain(root / PLUGIN, missing=True)
    if os.path.lexists(target):
        raise ValueError("Existing Voice plugin must not be overwritten")
    package = runtime._plain(package)
    if package.stat().st_size > 16 * 1024 * 1024 or _digest(package) != package_sha256:
        raise ValueError("Candidate SHA256 mismatch")
    _manifest(installer.inspect_package(package))
    _dependencies(root)
    with life._locked(base, approved, node_stopped):
        binding = life._read(base)
        if binding is None or PLUGIN not in binding["owners"] or not life._active(base):
            raise ValueError("Prepare and bind the private runtime first")
        life._verify(base, managed_python)
        # Never use a general ZIP extraction into the plugin directory.
        with tempfile.TemporaryDirectory(prefix=".voice-stage-", dir=root) as temp:
            stage = Path(temp) / PLUGIN
            stage.mkdir()
            with zipfile.ZipFile(package) as z:
                seen = set()
                total = 0
                for item in z.infolist():
                    parts = item.filename.split("/")
                    if (
                        len(parts) < 2
                        or parts[0] != PLUGIN
                        or any(
                            not x
                            or x in (".", "..")
                            or any(c in x for c in '\\:< >"|?*')
                            or x[-1] in " ."
                            or x.split(".")[0].upper()
                            in {
                                "CON",
                                "NUL",
                                "AUX",
                                "PRN",
                                *(f"COM{i}" for i in range(1, 10)),
                                *(f"LPT{i}" for i in range(1, 10)),
                            }
                            for x in parts
                        )
                        or stat.S_IFMT(item.external_attr >> 16) not in (0, stat.S_IFREG)
                        or item.is_dir()
                    ):
                        raise ValueError("Unsafe candidate member")
                    rel = "/".join(parts[1:])
                    key = rel.casefold()
                    total += item.file_size
                    if (
                        key in seen
                        or key == RECEIPT.casefold()
                        or total > 16 * 1024 * 1024
                        or len(seen) >= 128
                        or not (
                            rel
                            in {
                                "plugin.json",
                                "plugin.py",
                                "README.md",
                                "CHANGELOG.md",
                                "LICENSE",
                                "THIRD_PARTY_LICENSES.md",
                                "requirements.txt",
                                "requirements-piper.dev.txt",
                                "requirements-wake-word.dev.txt",
                                "requirements-piper-cuda.dev.lock",
                            }
                            or (
                                len(parts) == 3
                                and parts[1] == "mediahub_voice_core"
                                and parts[2].endswith(".py")
                            )
                        )
                    ):
                        raise ValueError("Unexpected candidate member")
                    seen.add(key)
                    dest = stage.joinpath(*parts[1:])
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    with dest.open("xb") as f:
                        f.write(z.read(item))
            if _digest(package) != package_sha256:
                raise ValueError("Candidate changed during registration")
            _manifest(json.loads((stage / "plugin.json").read_text(encoding="utf-8-sig")))
            if (
                not (stage / "plugin.py").is_file()
                or not (stage / "mediahub_voice_core/__init__.py").is_file()
            ):
                raise ValueError("Missing Voice entrypoint")
            doc = {
                "schema": 1,
                "scope": models.ACK,
                "package_sha256": package_sha256,
                "files": _snapshot(stage),
            }
            (stage / RECEIPT).write_text(json.dumps(doc, sort_keys=True), encoding="utf-8")
            stage.rename(target)
        try:
            verify_registration(target)
        except BaseException:
            # Target was created in this operation and contains only our files.
            if _snapshot(target) == doc["files"]:
                shutil.rmtree(target)
            raise
    return {
        "registered": True,
        "private_only": True,
        "capture_started": False,
        "production_ready": False,
        "package_sha256": package_sha256,
    }


def unregister_candidate(installer, *, runtime_root, approved=False, node_stopped=False):
    """Remove only a verified private package, not the models or shared runtime."""
    base = life._base(runtime_root)
    root = runtime._plain(installer.plugin_root)
    if root != base / "plugins":
        raise ValueError("Private plugin root mismatch")
    target = runtime._plain(root / PLUGIN)
    with life._locked(base, approved, node_stopped):
        if life._active(base):
            raise ValueError("Unbind Voice before removing package")
        _verify_files(target)
        for other in root.iterdir():
            if other == target or not other.is_dir():
                continue
            manifest = runtime._plain(other / "plugin.json", missing=True)
            if not manifest.exists():
                continue
            if manifest.stat().st_size > 1024 * 1024:
                raise ValueError("Dependency manifest too large")
            doc = json.loads(manifest.read_text(encoding="utf-8-sig"))
            if any(d.get("id") == PLUGIN for d in doc.get("dependencies", [])):
                raise ValueError("Voice package still required by another plugin")
        # Deletion is confined to the exact package snapshot verified above.
        shutil.rmtree(target)
    return {"unregistered": True, "runtime_retained": True, "production_ready": False}
