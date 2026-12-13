"""Private offline voice runtime provisioning. No production approval or model activation."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import subprocess
import tempfile
import zipfile
from pathlib import Path

# Exact archive and wheel pins from accepted VA-007c.2a. Local DEV only.
ARCHIVES = {
    "piper": {
        "bytes": 68495285,
        "sha256": "2f2d8e12821743bba23096e4b02f3041f4934464a98601ff04a6064ec3ab2dd9",
        "wheels": [
            {
                "name": "coloredlogs",
                "version": "15.0.1",
                "filename": "coloredlogs-15.0.1-py2.py3-none-any.whl",
                "bytes": 46018,
                "sha256": "612ee75c546f53e92e70049c9dbfcc18c935a2b9a53b66085ce9ef6a6e5c0934",
            },
            {
                "name": "flatbuffers",
                "version": "25.12.19",
                "filename": "flatbuffers-25.12.19-py2.py3-none-any.whl",
                "bytes": 26661,
                "sha256": "7634f50c427838bb021c2d66a3d1168e9d199b0607e6329399f04846d42e20b4",
            },
            {
                "name": "humanfriendly",
                "version": "10.1",
                "filename": "humanfriendly-10.1-py2.py3-none-any.whl",
                "bytes": 86889,
                "sha256": "4b81ab6caae69668d04ba85f5446bf193a96e98ecc585ed211043892e912ac87",
            },
            {
                "name": "mpmath",
                "version": "1.3.0",
                "filename": "mpmath-1.3.0-py3-none-any.whl",
                "bytes": 536198,
                "sha256": "a0b2b9fe80bbcd81a6647ff13108738cfb482d481d826cc0e02f5b35e5c88d2c",
            },
            {
                "name": "numpy",
                "version": "2.2.6",
                "filename": "numpy-2.2.6-cp312-cp312-win_amd64.whl",
                "bytes": 12614190,
                "sha256": "c1f9540be57940698ed329904db803cf7a402f3fc200bfe599334c9bd84a40b2",
            },
            {
                "name": "onnxruntime",
                "version": "1.20.0",
                "filename": "onnxruntime-1.20.0-cp312-cp312-win_amd64.whl",
                "bytes": 11322309,
                "sha256": "d5f23cbfeb546e16ffea81c28d2e796a53197fdc6c92540648e2aa53a7c7a637",
            },
            {
                "name": "packaging",
                "version": "26.4",
                "filename": "packaging-26.4-py3-none-any.whl",
                "bytes": 140049,
                "sha256": "81383611a09c1bc0b08b76e0fd5829d7c6824c65b27a6aee339da133f4233ea2",
            },
            {
                "name": "pathvalidate",
                "version": "3.3.1",
                "filename": "pathvalidate-3.3.1-py3-none-any.whl",
                "bytes": 24305,
                "sha256": "5263baab691f8e1af96092fa5137ee17df5bdfbd6cff1fcac4d6ef4bc2e1735f",
            },
            {
                "name": "pip",
                "version": "25.0.1",
                "filename": "pip-25.0.1-py3-none-any.whl",
                "bytes": 1841526,
                "sha256": "c46efd13b6aa8279f33f2864459c8ce587ea6a1a59ee20de055868d8f7688f7f",
            },
            {
                "name": "piper-tts",
                "version": "1.9.0",
                "filename": "piper_tts-1.9.0-cp39-abi3-win_amd64.whl",
                "bytes": 34797469,
                "sha256": "58f34a4fb6e95f9a114edde28c3bce238e241e867ccebae0ac56f760f2e6d0f8",
            },
            {
                "name": "protobuf",
                "version": "7.36.2",
                "filename": "protobuf-7.36.2-cp310-abi3-win_amd64.whl",
                "bytes": 456514,
                "sha256": "a300819d441e078a5608c0d3c709796bb548136058fda017ae51d425b44fd353",
            },
            {
                "name": "psutil",
                "version": "7.2.2",
                "filename": "psutil-7.2.2-cp37-abi3-win_amd64.whl",
                "bytes": 137737,
                "sha256": "eb7e81434c8d223ec4a219b5fc1c47d0417b12be7ea866e24fb5ad6e84b3d988",
            },
            {
                "name": "pyreadline3",
                "version": "3.5.6",
                "filename": "pyreadline3-3.5.6-py3-none-any.whl",
                "bytes": 85243,
                "sha256": "8449b734232e42a5dcd74048e39b60db2839a4c38cf3ae2bf7707d58b5389c0d",
            },
            {
                "name": "sympy",
                "version": "1.14.0",
                "filename": "sympy-1.14.0-py3-none-any.whl",
                "bytes": 6299353,
                "sha256": "e091cc3e99d2141a0ba2847328f5479b05d94a6635cb96148ccb3f34671bd8f5",
            },
        ],
    },
    "wake": {
        "bytes": 78414835,
        "sha256": "0a4e0ff535df5e843c359b00a1e47e4ca372daa566255c1183f2a2a3b92fafa1",
        "wheels": [
            {
                "name": "certifi",
                "version": "2026.11.20",
                "filename": "certifi-2026.11.20-py3-none-any.whl",
                "bytes": 127913,
                "sha256": "7422df25243767b9877031a2248cb14d09ddac9beee846f4cef3d5c9191d488f",
            },
            {
                "name": "charset-normalizer",
                "version": "3.5.3",
                "filename": "charset_normalizer-3.5.3-cp312-cp312-win_amd64.whl",
                "bytes": 214472,
                "sha256": "40b2ba91f0851aa864994b3c7022e4d96d09026717e6a72e44410d6fb3a74a13",
            },
            {
                "name": "cloudpickle",
                "version": "3.1.3",
                "filename": "cloudpickle-3.1.3-py3-none-any.whl",
                "bytes": 22399,
                "sha256": "1654f4f18e416447210a63c5c25a135d65a292156aa5fa519dfa4baf7726dddb",
            },
            {
                "name": "colorama",
                "version": "0.4.6",
                "filename": "colorama-0.4.6-py2.py3-none-any.whl",
                "bytes": 25335,
                "sha256": "4f1d9991f5acc0ca119f9d443620b77f9d6b33703e51011c16baf57afb285fc6",
            },
            {
                "name": "flatbuffers",
                "version": "25.12.19",
                "filename": "flatbuffers-25.12.19-py2.py3-none-any.whl",
                "bytes": 26661,
                "sha256": "7634f50c427838bb021c2d66a3d1168e9d199b0607e6329399f04846d42e20b4",
            },
            {
                "name": "idna",
                "version": "3.21",
                "filename": "idna-3.21-py3-none-any.whl",
                "bytes": 69750,
                "sha256": "387ab0bbea1ee7a196ea5b24eb007bad0242cc3127fe96713939942bc9e720d7",
            },
            {
                "name": "joblib",
                "version": "1.6.0",
                "filename": "joblib-1.6.0-py3-none-any.whl",
                "bytes": 306115,
                "sha256": "3dbbf9f6e4b592a2357b854608e980fe6390d131d7a82f011a377ef2ebef7aba",
            },
            {
                "name": "narwhals",
                "version": "2.30.0",
                "filename": "narwhals-2.30.0-py3-none-any.whl",
                "bytes": 510243,
                "sha256": "b46b33de7b34d75af41bfcb1e1c4cebf9f0426e2c5d1a72a88e57adae9ffefba",
            },
            {
                "name": "numpy",
                "version": "2.5.5",
                "filename": "numpy-2.5.5-cp312-cp312-win_amd64.whl",
                "bytes": 12580189,
                "sha256": "919eb420662b0b4ba34889df503f3d5329775b0c1d5f7e5f5af4fba8315b1e30",
            },
            {
                "name": "onnxruntime",
                "version": "1.32.0",
                "filename": "onnxruntime-1.32.0-cp312-cp312-win_amd64.whl",
                "bytes": 16698767,
                "sha256": "efe7456952c243a05a53d5b8732953625144642c2f3989094277f6217f0c0c40",
            },
            {
                "name": "openwakeword",
                "version": "0.6.0",
                "filename": "openwakeword-0.6.0-py3-none-any.whl",
                "bytes": 60690,
                "sha256": "6f423a4e3ae9dd0e3cd12b50ff8abf69679f687b4ab349d7c82c021c0e2abc9d",
            },
            {
                "name": "packaging",
                "version": "26.4",
                "filename": "packaging-26.4-py3-none-any.whl",
                "bytes": 140049,
                "sha256": "81383611a09c1bc0b08b76e0fd5829d7c6824c65b27a6aee339da133f4233ea2",
            },
            {
                "name": "pip",
                "version": "25.0.1",
                "filename": "pip-25.0.1-py3-none-any.whl",
                "bytes": 1841526,
                "sha256": "c46efd13b6aa8279f33f2864459c8ce587ea6a1a59ee20de055868d8f7688f7f",
            },
            {
                "name": "protobuf",
                "version": "7.36.2",
                "filename": "protobuf-7.36.2-cp310-abi3-win_amd64.whl",
                "bytes": 456514,
                "sha256": "a300819d441e078a5608c0d3c709796bb548136058fda017ae51d425b44fd353",
            },
            {
                "name": "requests",
                "version": "2.34.2",
                "filename": "requests-2.34.2-py3-none-any.whl",
                "bytes": 73075,
                "sha256": "2a0d60c172f83ac6ab31e4554906c0f3b3588d37b5cb939b1c061f4907e278e0",
            },
            {
                "name": "scikit-learn",
                "version": "1.9.1",
                "filename": "scikit_learn-1.9.1-cp312-cp312-win_amd64.whl",
                "bytes": 8262238,
                "sha256": "4b59abb30618121cc46b45972d6bf53a7128b4df4cd346c6ca6f4d5f9031e49c",
            },
            {
                "name": "scipy",
                "version": "1.18.1",
                "filename": "scipy-1.18.1-cp312-cp312-win_amd64.whl",
                "bytes": 36658278,
                "sha256": "5e4d44984abc0020154ea81b247adeddcc3ac5527b975ff798bd1ba0adc513c2",
            },
            {
                "name": "threadpoolctl",
                "version": "3.8.0",
                "filename": "threadpoolctl-3.8.0-py3-none-any.whl",
                "bytes": 32091,
                "sha256": "f1b49c82704d50f13ffae019c727b0fa4f6791a58f48f06a09c45face1be66da",
            },
            {
                "name": "tqdm",
                "version": "4.70.1",
                "filename": "tqdm-4.70.1-py3-none-any.whl",
                "bytes": 80199,
                "sha256": "c293e525e6fef9c20e8728fd4612df02a0aa31bb5fe91ecd93e123b1b7bffa73",
            },
            {
                "name": "urllib3",
                "version": "2.8.0",
                "filename": "urllib3-2.8.0-py3-none-any.whl",
                "bytes": 135717,
                "sha256": "0cf3cae568d36aa9576b28dfb35f11328f1cb974ca7647d9475ebb86c75ac6e3",
            },
        ],
    },
}


# VA-007j: exact private DEV CUDA wheels from VA-007i.1 Fix 1.
CUDA_WHEELS = [
    {
        "name": "nvidia-cublas-cu12",
        "version": "12.6.4.1",
        "filename": "nvidia_cublas_cu12-12.6.4.1-py3-none-win_amd64.whl",
        "bytes": 434535301,
        "sha256": "9e4fa264f4d8a4eb0cdbd34beadc029f453b3bafae02401e999cf3d5a5af75f8",
    },
    {
        "name": "nvidia-cuda-runtime-cu12",
        "version": "12.6.77",
        "filename": "nvidia_cuda_runtime_cu12-12.6.77-py3-none-win_amd64.whl",
        "bytes": 891773,
        "sha256": "86c58044c824bf3c173c49a2dbc7a6c8b53cb4e4dca50068be0bf64e9dab3f7f",
    },
    {
        "name": "nvidia-cudnn-cu12",
        "version": "9.10.2.21",
        "filename": "nvidia_cudnn_cu12-9.10.2.21-py3-none-win_amd64.whl",
        "bytes": 692992268,
        "sha256": "c6288de7d63e6cf62988f0923f96dc339cea362decb1bf5b3141883392a7d65e",
    },
    {
        "name": "nvidia-cufft-cu12",
        "version": "11.3.0.4",
        "filename": "nvidia_cufft_cu12-11.3.0.4-py3-none-win_amd64.whl",
        "bytes": 199356881,
        "sha256": "6048ebddfb90d09d2707efb1fd78d4e3a77cb3ae4dc60e19aab6be0ece2ae464",
    },
    {
        "name": "nvidia-curand-cu12",
        "version": "10.3.7.77",
        "filename": "nvidia_curand_cu12-10.3.7.77-py3-none-win_amd64.whl",
        "bytes": 55783873,
        "sha256": "6d6d935ffba0f3d439b7cd968192ff068fafd9018dbf1b85b37261b13cfc9905",
    },
    {
        "name": "onnxruntime-gpu",
        "version": "1.20.0",
        "filename": "onnxruntime_gpu-1.20.0-cp312-cp312-win_amd64.whl",
        "bytes": 279686161,
        "sha256": "7b217354ce20911405b9599e73c9fbbfe63047a95289efe72f53e611cf1688af",
    },
    {
        "name": "nvidia-nvjitlink-cu12",
        "version": "12.6.85",
        "filename": "nvidia_nvjitlink_cu12-12.6.85-py3-none-win_amd64.whl",
        "bytes": 161908572,
        "sha256": "e61120e52ed675747825cdd16febc6a0730537451d867ee58bee3853b1b13d1c",
    },
]
CUDA_ACK = "private_dev_cuda_license_acknowledged"


def _plain(path, *, missing=False):
    path = Path(path).absolute()
    for item in [*reversed(path.parents), path]:
        try:
            info = item.lstat()
        except FileNotFoundError:
            if missing:
                continue
            raise
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError(f"Linked path refused: {item}")
    return path


def _hash(stream):
    return hashlib.file_digest(stream, "sha256").hexdigest()


def _lock_text(spec):
    return "".join(
        f"{w['name']}=={w['version']} --hash=sha256:{w['sha256']}\n"
        for w in sorted(spec["wheels"], key=lambda w: w["name"])
    )


def _extract(archive, spec, folder):
    archive = _plain(archive)
    if not archive.is_file() or archive.stat().st_size != spec["bytes"]:
        raise ValueError("Offline archive missing or wrong size")
    with archive.open("rb") as raw:
        if _hash(raw) != spec["sha256"]:
            raise ValueError("Offline archive SHA256 mismatch")
        raw.seek(0)
        with zipfile.ZipFile(raw) as z:
            expected = {"README.txt", "requirements.lock", "wheel_manifest.json"} | {
                "wheels/" + w["filename"] for w in spec["wheels"]
            }
            if len(z.namelist()) != len(expected) or set(z.namelist()) != expected:
                raise ValueError("Unexpected archive contents")
            if any(stat.S_ISLNK(i.external_attr >> 16) for i in z.infolist()):
                raise ValueError("Linked archive member")
            lock = _lock_text(spec).encode("ascii")
            if z.read("requirements.lock") != lock:
                raise ValueError("Wheel lock mismatch")
            folder.mkdir()
            for wheel in spec["wheels"]:
                name = wheel["filename"]
                if (
                    Path(name).name != name
                    or "\\" in name
                    or ":" in name
                    or not name.endswith(".whl")
                ):
                    raise ValueError("Invalid wheel filename")
                member = "wheels/" + name
                if z.getinfo(member).file_size != wheel["bytes"]:
                    raise ValueError("Wheel size mismatch")
                with z.open(member) as src, (folder / name).open("xb") as dst:
                    shutil.copyfileobj(src, dst)
                with (folder / name).open("rb") as f:
                    if _hash(f) != wheel["sha256"]:
                        raise ValueError("Wheel hash mismatch")
            (folder / "requirements.lock").write_bytes(lock)


def _run(args, timeout=600):
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.upper().startswith(("PIP_", "PYTHON")) and k.upper() != "VIRTUAL_ENV"
    }
    env.update(
        PIP_CONFIG_FILE=os.devnull,
        PIP_NO_INPUT="1",
        CUDA_VISIBLE_DEVICES="-1",
        PYTHONIOENCODING="utf-8",
    )
    result = subprocess.run(
        [str(x) for x in args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        timeout=timeout,
    )
    if result.returncode:
        raise RuntimeError(
            f"Voice runtime command failed ({result.returncode}): "
            + (result.stderr or result.stdout)[-2000:]
        )
    return result.stdout


_HEALTH = """import sys,json,re,struct
from pathlib import Path
from importlib.metadata import distributions
import onnxruntime as ort
kind,base,pins=sys.argv[1:]
assert sys.version_info[:3]==(3,12,10) and struct.calcsize('P')==8
assert sys.platform=='win32' and sys.prefix!=sys.base_prefix
assert Path(sys.base_prefix).resolve()==Path(base).resolve()
norm=lambda s:re.sub(r'[-_.]+','-',s).lower()
actual={norm(x.metadata['Name']):x.version for x in distributions()}
assert actual==json.loads(pins),(actual,json.loads(pins))
assert 'CPUExecutionProvider' in ort.get_available_providers()
assert ('CUDAExecutionProvider' in ort.get_available_providers()) == (kind=='piper_cuda')
if kind in ('piper','piper_cuda'):
 import piper
else:
 import openwakeword.model
print(json.dumps({'packages':actual,'providers':ort.get_available_providers()}))
"""


def _health(kind, root, managed, spec):
    folder = "venv_cuda" if kind == "piper_cuda" else "venv"
    python = _plain(root / folder / "Scripts" / "python.exe")
    cfg = _plain(root / folder / "pyvenv.cfg")
    values = dict(
        (k.strip().lower(), v.strip())
        for k, v in (
            line.split("=", 1)
            for line in cfg.read_text(encoding="utf-8").splitlines()
            if "=" in line
        )
    )
    if (
        values.get("include-system-site-packages", "").lower() != "false"
        or not values.get("home")
        or Path(values["home"]).resolve() != managed.parent.resolve()
    ):
        raise ValueError("Voice runtime is not isolated or uses a different Python")
    pins = {w["name"]: w["version"] for w in spec["wheels"]}
    info = json.loads(
        _run([python, "-I", "-B", "-c", _HEALTH, kind, managed.parent, json.dumps(pins)], 120)
    )
    try:
        _run([python, "-I", "-B", "-m", "pip", "--isolated", "check"], 120)
    except RuntimeError as exc:
        # Only the tested upstream metadata mismatch is allowed. All other failures abort.
        if kind != "piper_cuda" or str(exc).strip() != (
            "Voice runtime command failed (1): "
            "piper-tts 1.9.0 requires onnxruntime, which is not installed."
        ):
            raise
        info["pip_metadata_exception"] = (
            "piper-tts requires onnxruntime; isolated onnxruntime-gpu replaces it"
        )
    return {"python": str(python), "health": info}


def _marker(kind, managed, spec, scope="private_dev_only"):
    return {
        "schema": 1,
        "profile": kind,
        "archive_sha256": spec["sha256"],
        "managed_python": str(managed.resolve()),
        "scope": scope,
        "redistribution_approved": False,
    }


def _is_windows():
    return os.name == "nt"


def cuda_spec():
    return {
        "wheels": [w for w in ARCHIVES["piper"]["wheels"] if w["name"] != "onnxruntime"]
        + CUDA_WHEELS
    }


def _cuda_receipt(managed, scope="private_dev_only", specs=None):
    specs = ARCHIVES if specs is None else specs
    return {
        "schema": 1,
        "profile": "piper_cuda",
        "managed_python": str(managed.resolve()),
        "cpu_archive_sha256": specs["piper"]["sha256"],
        "wheels": {w["filename"]: w["sha256"] for w in cuda_spec()["wheels"]},
        "scope": scope,
        "redistribution_approved": False,
    }


def _cuda_inputs(cuda_wheels, acknowledgement, expected_ack=CUDA_ACK):
    if cuda_wheels is None:
        if acknowledgement is not None:
            raise ValueError("CUDA acknowledgement without wheels")
        return False
    if acknowledgement != expected_ack:
        raise ValueError("Explicit private CUDA license acknowledgement required")
    if not isinstance(cuda_wheels, dict) or set(cuda_wheels) != {
        w["filename"] for w in CUDA_WHEELS
    }:
        raise ValueError("All seven exact CUDA wheels required")
    for w in CUDA_WHEELS:
        path = _plain(cuda_wheels[w["filename"]])
        if not path.is_file() or path.stat().st_size != w["bytes"]:
            raise ValueError("CUDA wheel missing or wrong size: " + w["filename"])
        with path.open("rb") as f:
            if _hash(f) != w["sha256"]:
                raise ValueError("CUDA wheel hash mismatch: " + w["filename"])
    return True


def _stage_cuda(cpu_folder, cuda_wheels, folder):
    folder.mkdir()
    for w in cuda_spec()["wheels"]:
        name = w["filename"]
        src = _plain(cuda_wheels[name] if name in cuda_wheels else cpu_folder / name)
        dst = folder / name
        with src.open("rb") as f, dst.open("xb") as g:
            shutil.copyfileobj(f, g)
        with dst.open("rb") as f:
            if dst.stat().st_size != w["bytes"] or _hash(f) != w["sha256"]:
                raise ValueError("Staged CUDA wheel mismatch: " + name)
    (folder / "requirements.lock").write_text(_lock_text(cuda_spec()), encoding="ascii")


def verify_cuda(root, managed, scope="private_dev_only", specs=None):
    root = _plain(root)
    marker = _plain(root / "cuda_runtime_receipt.json")
    if marker.stat().st_size > 32768 or json.loads(
        marker.read_text(encoding="utf-8")
    ) != _cuda_receipt(managed, scope, specs):
        raise ValueError("Invalid CUDA runtime receipt")
    return _health("piper_cuda", root, managed, cuda_spec())


def _install_cuda(root, managed, folder, scope="private_dev_only", specs=None):
    venv = root / "venv_cuda"
    _run([managed, "-I", "-m", "venv", venv], 300)
    python = venv / "Scripts" / "python.exe"
    _run(
        [
            python,
            "-I",
            "-m",
            "pip",
            "--isolated",
            "install",
            "--disable-pip-version-check",
            "--no-index",
            "--no-deps",
            "--force-reinstall",
            "--require-hashes",
            "--no-cache-dir",
            "--find-links",
            folder,
            "-r",
            folder / "requirements.lock",
        ],
        1800,
    )
    info = _health("piper_cuda", root, managed, cuda_spec())
    with (root / "cuda_runtime_receipt.json").open("x", encoding="utf-8") as f:
        json.dump(_cuda_receipt(managed, scope, specs), f, indent=2)
    return info


def prepare_dev(root, managed_python, archives, *, approved=False, cuda_wheels=None, cuda_ack=None):
    return _prepare_profiles(
        root,
        managed_python,
        archives,
        approved=approved,
        cuda_wheels=cuda_wheels,
        cuda_ack=cuda_ack,
    )


def prepare_release(
    root, managed_python, archives, *, approved=False, cuda_wheels=None, license_ack=None
):
    from . import voice_release_assets as release

    if license_ack != release.RELEASE_ACK:
        raise ValueError("Explicit Voice model terms acceptance required")
    return _prepare_profiles(
        root,
        managed_python,
        archives,
        approved=approved,
        cuda_wheels=cuda_wheels,
        cuda_ack=license_ack if cuda_wheels is not None else None,
        specs=release.runtime_specs(),
        scope=release.RELEASE_SCOPE,
        expected_ack=release.RELEASE_ACK,
    )


def _prepare_profiles(
    root,
    managed_python,
    archives,
    *,
    approved=False,
    cuda_wheels=None,
    cuda_ack=None,
    specs=None,
    scope="private_dev_only",
    expected_ack=CUDA_ACK,
):
    """Explicit private DEV provisioning; no network, no models, no plugin publication.

    Caller must supply a stopped, dedicated test runtime root. Existing profiles are
    never replaced or deleted. New profiles are removed on failure of either install.
    """
    specs = ARCHIVES if specs is None else specs
    if approved is not True:
        raise ValueError("Explicit Voice installation approval required")
    if not _is_windows():
        raise ValueError("Windows-only runtime packages")
    if not isinstance(archives, dict) or set(archives) != set(specs):
        raise ValueError("Both exact local offline archives required")
    wants_cuda = _cuda_inputs(cuda_wheels, cuda_ack, expected_ack)
    root = _plain(root, missing=True)
    managed = Path(managed_python).resolve(strict=True)
    # Existing shared portable Python may be reached through a DEV junction; only
    # its resolved executable is used, never a copied or relocated venv.
    managed = _plain(managed)
    _run(
        [
            managed,
            "-I",
            "-B",
            "-c",
            "import sys,struct,venv,ensurepip; assert sys.platform=='win32' and sys.versi"
            "on_info[:3]==(3,12,10) and struct.calcsize('P')==8",
        ],
        30,
    )
    root.mkdir(parents=True, exist_ok=True)
    lock = root / ".voice-runtime-install.lock"
    with lock.open("x", encoding="ascii") as f:
        f.write("managed Voice runtime installation\n")
    created = []
    result = {}
    try:
        with tempfile.TemporaryDirectory(
            prefix="mhvoice-wheels-", dir=root if scope != "private_dev_only" else None
        ) as tmp:
            work = Path(tmp)
            # Validate both sets before changing either profile.
            for kind, spec in specs.items():
                _extract(archives[kind], spec, work / kind)
            if wants_cuda:
                _stage_cuda(work / "piper", cuda_wheels, work / "piper_cuda")
            for kind, spec in specs.items():
                target = _plain(root / kind, missing=True)
                marker = target / "runtime_receipt.json"
                wanted = _marker(kind, managed, spec, scope)
                if target.exists():
                    if (
                        not marker.is_file()
                        or _plain(marker).stat().st_size > 8192
                        or json.loads(marker.read_text(encoding="utf-8")) != wanted
                    ):
                        raise ValueError(f"Existing {kind} runtime not recognized; no overwrite")
                    result[kind] = {**_health(kind, target, managed, spec), "reused": True}
                    if kind == "piper":
                        has_cuda = os.path.lexists(target / "venv_cuda") or os.path.lexists(
                            target / "cuda_runtime_receipt.json"
                        )
                        if wants_cuda and not has_cuda:
                            raise ValueError(
                                'CUDA requires a fresh managed runtime; existing CPU prof'
                                'ile preserved'
                            )
                        if has_cuda:
                            result["piper_cuda"] = {
                                **verify_cuda(target, managed, scope, specs),
                                "reused": True,
                            }
                    continue
                target.mkdir(exist_ok=False)
                created.append(target)
                venv = target / "venv"
                _run([managed, "-I", "-m", "venv", venv], 300)
                python = venv / "Scripts" / "python.exe"
                folder = work / kind
                _run(
                    [
                        python,
                        "-I",
                        "-m",
                        "pip",
                        "--isolated",
                        "install",
                        "--disable-pip-version-check",
                        "--no-index",
                        "--no-deps",
                        "--force-reinstall",
                        "--require-hashes",
                        "--no-cache-dir",
                        "--find-links",
                        folder,
                        "-r",
                        folder / "requirements.lock",
                    ],
                    1200,
                )
                info = _health(kind, target, managed, spec)
                with marker.open("x", encoding="utf-8") as f:
                    json.dump(wanted, f, indent=2)
                result[kind] = {**info, "reused": False}
                if kind == "piper" and wants_cuda:
                    result["piper_cuda"] = {
                        **_install_cuda(target, managed, work / "piper_cuda", scope, specs),
                        "reused": False,
                    }
        return {
            "ready": True,
            "scope": scope,
            "production_ready": False,
            "models_ready": False,
            "profiles": result,
        }
    except BaseException:
        for target in reversed(created):
            # Only directories created by this invocation, under its exclusive lock.
            _plain(target)
            shutil.rmtree(target)
        raise
    finally:
        lock.unlink()
