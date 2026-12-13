"""Release guard: permit regular Voice code, not private Voice assets.

The release pins identify verified published assets. Technical availability and
redistribution review are separate. This guard checks pins and rejects bundled
private assets; it does not grant rights or perform downloads.
"""

import argparse
import ast
import re
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VOICE_SOURCE_PATHS = (
    "windows_compute_node/runtime_support/voice_runtime.py",
    "windows_compute_node/runtime_support/voice_models.py",
    "windows_compute_node/runtime_support/voice_lifecycle.py",
    "windows_compute_node/runtime_support/voice_tool_manager.py",
    "windows_compute_node/runtime_support/voice_tool_download.py",
    "windows_compute_node/runtime_support/voice_install_control.py",
    "windows_compute_node/runtime_support/voice_model_groups.py",
    "windows_compute_node/runtime_support/voice_private_registration.py",
    "windows_compute_node/service/voice_tool_api.py",
    "windows_compute_node/service/voice_settings_web.py",
    "windows_compute_node/tray/voice_settings_window.py",
)
PROVIDER = "windows_compute_node/runtime_support/voice_release_assets.py"
BASE_URL = "https://github.com/Master0701/MediaHub_Tools/releases/download/mediahub-tools/"
ASSET_NAMES = {
    "voice-piper": "MediaHub_Voice_piper_CPython312_win_amd64_v0.1.0.zip",
    "voice-wake": "MediaHub_Voice_wake_CPython312_win_amd64_v0.1.0.zip",
    "voice-piper-cuda-addon": "MediaHub_Voice_piper_cuda_addon_CPython312_win_amd64_v0.1.0.zip",
    "jarvis-high": "MediaHub_Voice_Model_jarvis-high_v0.1.0.zip",
    "jarvis-medium": "MediaHub_Voice_Model_jarvis-medium_v0.1.0.zip",
    "wake-feature-models": "MediaHub_Voice_Model_wake-feature-models_v0.1.0.zip",
    "hey-jarvis": "MediaHub_Voice_Model_hey-jarvis_v0.1.0.zip",
    "voice-piper-source": "MediaHub_Voice_Piper_Source_v0.1.0.zip",
    "voice-license-information": "MediaHub_Voice_License_Information_v0.1.0.zip",
}
# These are installation data or explicit development markers, not Python code.
MARKER = re.compile(
    r"(?:^|/)(?:voice_reviewed_runtime|voice_managed_runtime|voice_managed_models|"
    r"voice_assistant|mediahub_voice_core|hey[_-]jarvis[^/]*|piper-de_de-jarvis[^/]*|"
    r"mediahub[_-]voice[_-][^/]*)(?:/|\.|$)|DEV_UNREVIEWED|(?:^|[_.-])dev(?:[_.-]|$)",
    re.I,
)


def load_pins(root):
    p = root / PROVIDER
    if not p.is_file() or p.is_symlink():
        raise RuntimeError("Regular Voice release provider missing: " + str(p))
    tree = ast.parse(p.read_text(encoding="utf-8-sig"), filename=str(p))
    matches = [
        n
        for n in tree.body
        if isinstance(n, ast.Assign)
        and len(n.targets) == 1
        and isinstance(n.targets[0], ast.Name)
        and n.targets[0].id == "ASSETS"
    ]
    if len(matches) != 1:
        raise RuntimeError("Voice ASSETS declaration missing or ambiguous")
    pins = ast.literal_eval(matches[0].value)
    if not isinstance(pins, dict) or set(pins) != set(ASSET_NAMES):
        raise RuntimeError("Voice release asset list incomplete or unexpected")
    return pins


def check_source(root=ROOT):
    root = Path(root)
    found = [
        rel for rel in VOICE_SOURCE_PATHS if (root / rel).exists() or (root / rel).is_symlink()
    ]
    if not found and not (root / PROVIDER).exists():
        return
    pins = load_pins(root)
    pending = []
    for key, name in ASSET_NAMES.items():
        r = pins[key]
        if (
            not isinstance(r, dict)
            or r.get("id") != key
            or not isinstance(r.get("asset"), str)
            or not re.fullmatch(
                re.escape(name.removesuffix("0.1.0.zip")) + r"\d+\.\d+\.\d+\.zip", r["asset"]
            )
            or r.get("download_url") != BASE_URL + r["asset"]
            or not re.fullmatch(r"[0-9a-f]{64}", str(r.get("sha256", "")))
            or type(r.get("bytes")) is not int
            or r["bytes"] <= 0
        ):
            raise RuntimeError("Invalid Voice release pin: " + key)
        if r.get("release_ready") is not True or r.get("allow_download") is not True:
            pending.append(key)
    if pending:
        print("[WARN] Voice Tools publication pending: " + ", ".join(pending))
    review_pending = [key for key, row in pins.items() if row.get("rights_review") != "APPROVED"]
    if review_pending:
        print("[WARN] Voice redistribution documentation pending: " + ", ".join(review_pending))


def check_zip(path):
    with zipfile.ZipFile(path) as archive:
        for entry in archive.infolist():
            name = entry.filename.replace("\\", "/")
            if MARKER.search(name):
                raise RuntimeError(
                    "Separate/private runtime or plugin asset in Windows archive: " + name
                )


def check_assets(directory):
    archives = sorted(directory.glob("*.zip"))
    if not archives:
        raise RuntimeError("No Windows release ZIP to inspect")
    for path in archives:
        check_zip(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets", type=Path)
    args = parser.parse_args()
    check_source()
    if args.assets is not None:
        check_assets(args.assets)
    print("[OK] Regular Voice release pins checked; no separate/private assets bundled.")


if __name__ == "__main__":
    main()
