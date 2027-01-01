# -*- mode: python ; coding: utf-8 -*-

from importlib.metadata import version
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files


WINDOWS_NODE = Path(SPECPATH).resolve()
REPO_ROOT = WINDOWS_NODE.parent
ENTRYPOINT = WINDOWS_NODE / "main.py"

# Local builds and CI must embed the same reviewed Windows CA version.
ca_pin = next(
    line.split("==", 1)[1]
    for line in (WINDOWS_NODE / "requirements-windows.txt").read_text(encoding="utf-8").splitlines()
    if line.startswith("certifi==")
)
if version("certifi") != ca_pin:
    raise RuntimeError(
        f"Windows CA bundle needs certifi=={ca_pin}; install requirements-windows.txt first"
    )


if not ENTRYPOINT.is_file():
    raise RuntimeError(
        f"Windows Compute Node entrypoint fehlt: {ENTRYPOINT}"
    )


a = Analysis(
    [str(ENTRYPOINT)],
    pathex=[str(REPO_ROOT)],
    binaries=[],
    datas=[
        (
            str(WINDOWS_NODE / "assets" / "MediaHub-Compute-Node.ico"),
            "assets",
        ),
    ] + collect_data_files("certifi", includes=["cacert.pem"]),
    hiddenimports=[
        "pystray._win32",
        "sqlite3",
        "_sqlite3",
        "cryptography",
        "cryptography.hazmat.bindings._rust",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="MediaHub-Compute-Node",
    icon=str(
        WINDOWS_NODE
        / "assets"
        / "MediaHub-Compute-Node.ico"
    ),
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
