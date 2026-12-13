"""VA-007k.1: pinned Windows Node Voice tool candidates and verified transfer.

No network on import or plan. DEV candidates are not approved downloads.
The existing voice_runtime.prepare_dev remains the installer. No installation here.
"""

from __future__ import annotations

import hashlib
import os
import stat
import tempfile
import urllib.request
from copy import deepcopy
from pathlib import Path
from urllib.parse import urlsplit

PACKAGES = [
    {
        "id": "voice-piper",
        "display_name": "Voice Piper CPU",
        "package_name": "MediaHub_Voice_piper_CPython312_win_amd64.zip",
        "candidate_asset": "MediaHub_Voice_piper_CPython312_win_amd64_DEV_UNREVIEWED.zip",
        "package_path": 'release/voice-runtime/MediaHub_Voice_piper_CP'
        'ython312_win_amd64_DEV_UNREVIEWED.zip',
        "package_sha256": "2f2d8e12821743bba23096e4b02f3041f4934464a98601ff04a6064ec3ab2dd9",
        "package_bytes": 68495285,
        "package_version": "0.1.0-dev",
        "platform": "windows",
        "architecture": "x64",
        "node_targets": ["windows_compute"],
        "python_version": "3.12.10",
        "acceleration": "cpu",
        "optional": True,
        "depends_on": ["python-runtime"],
        "installation_type": "node_managed_offline_wheels",
        "system_installation": False,
        "license": "Multiple - see central catalog",
        "license_catalog": "licenses/voice-runtime/catalog.json",
        "repository": "Master0701/MediaHub_Tools",
        "release_tag": "mediahub-tools",
        "release_api": "https://api.github.com/repos/Master0701/MediaHub_Tools/releases/tags/mediahub-tools",
        "planned_download_url": "https://github.com/Master0701/MediaHub_Tools/releases/download/mediahub-tools/MediaHub_Voice_piper_CPython312_win_amd64.zip",
        "rights_review": "PENDING",
        "release_ready": False,
        "allow_download": False,
        "allow_upload": False,
        "installation_enabled": False,
        "wheels": [
            {
                "bytes": 46018,
                "filename": "coloredlogs-15.0.1-py2.py3-none-any.whl",
                "name": "coloredlogs",
                "sha256": "612ee75c546f53e92e70049c9dbfcc18c935a2b9a53b66085ce9ef6a6e5c0934",
                "version": "15.0.1",
            },
            {
                "bytes": 26661,
                "filename": "flatbuffers-25.12.19-py2.py3-none-any.whl",
                "name": "flatbuffers",
                "sha256": "7634f50c427838bb021c2d66a3d1168e9d199b0607e6329399f04846d42e20b4",
                "version": "25.12.19",
            },
            {
                "bytes": 86889,
                "filename": "humanfriendly-10.1-py2.py3-none-any.whl",
                "name": "humanfriendly",
                "sha256": "4b81ab6caae69668d04ba85f5446bf193a96e98ecc585ed211043892e912ac87",
                "version": "10.1",
            },
            {
                "bytes": 536198,
                "filename": "mpmath-1.3.0-py3-none-any.whl",
                "name": "mpmath",
                "sha256": "a0b2b9fe80bbcd81a6647ff13108738cfb482d481d826cc0e02f5b35e5c88d2c",
                "version": "1.3.0",
            },
            {
                "bytes": 12614190,
                "filename": "numpy-2.2.6-cp312-cp312-win_amd64.whl",
                "name": "numpy",
                "sha256": "c1f9540be57940698ed329904db803cf7a402f3fc200bfe599334c9bd84a40b2",
                "version": "2.2.6",
            },
            {
                "bytes": 11322309,
                "filename": "onnxruntime-1.20.0-cp312-cp312-win_amd64.whl",
                "name": "onnxruntime",
                "sha256": "d5f23cbfeb546e16ffea81c28d2e796a53197fdc6c92540648e2aa53a7c7a637",
                "version": "1.20.0",
            },
            {
                "bytes": 140049,
                "filename": "packaging-26.4-py3-none-any.whl",
                "name": "packaging",
                "sha256": "81383611a09c1bc0b08b76e0fd5829d7c6824c65b27a6aee339da133f4233ea2",
                "version": "26.4",
            },
            {
                "bytes": 24305,
                "filename": "pathvalidate-3.3.1-py3-none-any.whl",
                "name": "pathvalidate",
                "sha256": "5263baab691f8e1af96092fa5137ee17df5bdfbd6cff1fcac4d6ef4bc2e1735f",
                "version": "3.3.1",
            },
            {
                "bytes": 1841526,
                "filename": "pip-25.0.1-py3-none-any.whl",
                "name": "pip",
                "sha256": "c46efd13b6aa8279f33f2864459c8ce587ea6a1a59ee20de055868d8f7688f7f",
                "version": "25.0.1",
            },
            {
                "bytes": 34797469,
                "filename": "piper_tts-1.9.0-cp39-abi3-win_amd64.whl",
                "name": "piper-tts",
                "sha256": "58f34a4fb6e95f9a114edde28c3bce238e241e867ccebae0ac56f760f2e6d0f8",
                "version": "1.9.0",
            },
            {
                "bytes": 456514,
                "filename": "protobuf-7.36.2-cp310-abi3-win_amd64.whl",
                "name": "protobuf",
                "sha256": "a300819d441e078a5608c0d3c709796bb548136058fda017ae51d425b44fd353",
                "version": "7.36.2",
            },
            {
                "bytes": 137737,
                "filename": "psutil-7.2.2-cp37-abi3-win_amd64.whl",
                "name": "psutil",
                "sha256": "eb7e81434c8d223ec4a219b5fc1c47d0417b12be7ea866e24fb5ad6e84b3d988",
                "version": "7.2.2",
            },
            {
                "bytes": 85243,
                "filename": "pyreadline3-3.5.6-py3-none-any.whl",
                "name": "pyreadline3",
                "sha256": "8449b734232e42a5dcd74048e39b60db2839a4c38cf3ae2bf7707d58b5389c0d",
                "version": "3.5.6",
            },
            {
                "bytes": 6299353,
                "filename": "sympy-1.14.0-py3-none-any.whl",
                "name": "sympy",
                "sha256": "e091cc3e99d2141a0ba2847328f5479b05d94a6635cb96148ccb3f34671bd8f5",
                "version": "1.14.0",
            },
        ],
    },
    {
        "id": "voice-wake",
        "display_name": "Voice Wake-Word",
        "package_name": "MediaHub_Voice_wake_CPython312_win_amd64.zip",
        "candidate_asset": "MediaHub_Voice_wake_CPython312_win_amd64_DEV_UNREVIEWED.zip",
        "package_path": 'release/voice-runtime/MediaHub_Voice_wake_CPy'
        'thon312_win_amd64_DEV_UNREVIEWED.zip',
        "package_sha256": "0a4e0ff535df5e843c359b00a1e47e4ca372daa566255c1183f2a2a3b92fafa1",
        "package_bytes": 78414835,
        "package_version": "0.1.0-dev",
        "platform": "windows",
        "architecture": "x64",
        "node_targets": ["windows_compute"],
        "python_version": "3.12.10",
        "acceleration": "cpu",
        "optional": True,
        "depends_on": ["python-runtime"],
        "installation_type": "node_managed_offline_wheels",
        "system_installation": False,
        "license": "Multiple - see central catalog",
        "license_catalog": "licenses/voice-runtime/catalog.json",
        "repository": "Master0701/MediaHub_Tools",
        "release_tag": "mediahub-tools",
        "release_api": "https://api.github.com/repos/Master0701/MediaHub_Tools/releases/tags/mediahub-tools",
        "planned_download_url": "https://github.com/Master0701/MediaHub_Tools/releases/download/mediahub-tools/MediaHub_Voice_wake_CPython312_win_amd64.zip",
        "rights_review": "PENDING",
        "release_ready": False,
        "allow_download": False,
        "allow_upload": False,
        "installation_enabled": False,
        "wheels": [
            {
                "bytes": 127913,
                "filename": "certifi-2026.11.20-py3-none-any.whl",
                "name": "certifi",
                "sha256": "7422df25243767b9877031a2248cb14d09ddac9beee846f4cef3d5c9191d488f",
                "version": "2026.11.20",
            },
            {
                "bytes": 214472,
                "filename": "charset_normalizer-3.5.3-cp312-cp312-win_amd64.whl",
                "name": "charset-normalizer",
                "sha256": "40b2ba91f0851aa864994b3c7022e4d96d09026717e6a72e44410d6fb3a74a13",
                "version": "3.5.3",
            },
            {
                "bytes": 22399,
                "filename": "cloudpickle-3.1.3-py3-none-any.whl",
                "name": "cloudpickle",
                "sha256": "1654f4f18e416447210a63c5c25a135d65a292156aa5fa519dfa4baf7726dddb",
                "version": "3.1.3",
            },
            {
                "bytes": 25335,
                "filename": "colorama-0.4.6-py2.py3-none-any.whl",
                "name": "colorama",
                "sha256": "4f1d9991f5acc0ca119f9d443620b77f9d6b33703e51011c16baf57afb285fc6",
                "version": "0.4.6",
            },
            {
                "bytes": 26661,
                "filename": "flatbuffers-25.12.19-py2.py3-none-any.whl",
                "name": "flatbuffers",
                "sha256": "7634f50c427838bb021c2d66a3d1168e9d199b0607e6329399f04846d42e20b4",
                "version": "25.12.19",
            },
            {
                "bytes": 69750,
                "filename": "idna-3.21-py3-none-any.whl",
                "name": "idna",
                "sha256": "387ab0bbea1ee7a196ea5b24eb007bad0242cc3127fe96713939942bc9e720d7",
                "version": "3.21",
            },
            {
                "bytes": 306115,
                "filename": "joblib-1.6.0-py3-none-any.whl",
                "name": "joblib",
                "sha256": "3dbbf9f6e4b592a2357b854608e980fe6390d131d7a82f011a377ef2ebef7aba",
                "version": "1.6.0",
            },
            {
                "bytes": 510243,
                "filename": "narwhals-2.30.0-py3-none-any.whl",
                "name": "narwhals",
                "sha256": "b46b33de7b34d75af41bfcb1e1c4cebf9f0426e2c5d1a72a88e57adae9ffefba",
                "version": "2.30.0",
            },
            {
                "bytes": 12580189,
                "filename": "numpy-2.5.5-cp312-cp312-win_amd64.whl",
                "name": "numpy",
                "sha256": "919eb420662b0b4ba34889df503f3d5329775b0c1d5f7e5f5af4fba8315b1e30",
                "version": "2.5.5",
            },
            {
                "bytes": 16698767,
                "filename": "onnxruntime-1.32.0-cp312-cp312-win_amd64.whl",
                "name": "onnxruntime",
                "sha256": "efe7456952c243a05a53d5b8732953625144642c2f3989094277f6217f0c0c40",
                "version": "1.32.0",
            },
            {
                "bytes": 60690,
                "filename": "openwakeword-0.6.0-py3-none-any.whl",
                "name": "openwakeword",
                "sha256": "6f423a4e3ae9dd0e3cd12b50ff8abf69679f687b4ab349d7c82c021c0e2abc9d",
                "version": "0.6.0",
            },
            {
                "bytes": 140049,
                "filename": "packaging-26.4-py3-none-any.whl",
                "name": "packaging",
                "sha256": "81383611a09c1bc0b08b76e0fd5829d7c6824c65b27a6aee339da133f4233ea2",
                "version": "26.4",
            },
            {
                "bytes": 1841526,
                "filename": "pip-25.0.1-py3-none-any.whl",
                "name": "pip",
                "sha256": "c46efd13b6aa8279f33f2864459c8ce587ea6a1a59ee20de055868d8f7688f7f",
                "version": "25.0.1",
            },
            {
                "bytes": 456514,
                "filename": "protobuf-7.36.2-cp310-abi3-win_amd64.whl",
                "name": "protobuf",
                "sha256": "a300819d441e078a5608c0d3c709796bb548136058fda017ae51d425b44fd353",
                "version": "7.36.2",
            },
            {
                "bytes": 73075,
                "filename": "requests-2.34.2-py3-none-any.whl",
                "name": "requests",
                "sha256": "2a0d60c172f83ac6ab31e4554906c0f3b3588d37b5cb939b1c061f4907e278e0",
                "version": "2.34.2",
            },
            {
                "bytes": 8262238,
                "filename": "scikit_learn-1.9.1-cp312-cp312-win_amd64.whl",
                "name": "scikit-learn",
                "sha256": "4b59abb30618121cc46b45972d6bf53a7128b4df4cd346c6ca6f4d5f9031e49c",
                "version": "1.9.1",
            },
            {
                "bytes": 36658278,
                "filename": "scipy-1.18.1-cp312-cp312-win_amd64.whl",
                "name": "scipy",
                "sha256": "5e4d44984abc0020154ea81b247adeddcc3ac5527b975ff798bd1ba0adc513c2",
                "version": "1.18.1",
            },
            {
                "bytes": 32091,
                "filename": "threadpoolctl-3.8.0-py3-none-any.whl",
                "name": "threadpoolctl",
                "sha256": "f1b49c82704d50f13ffae019c727b0fa4f6791a58f48f06a09c45face1be66da",
                "version": "3.8.0",
            },
            {
                "bytes": 80199,
                "filename": "tqdm-4.70.1-py3-none-any.whl",
                "name": "tqdm",
                "sha256": "c293e525e6fef9c20e8728fd4612df02a0aa31bb5fe91ecd93e123b1b7bffa73",
                "version": "4.70.1",
            },
            {
                "bytes": 135717,
                "filename": "urllib3-2.8.0-py3-none-any.whl",
                "name": "urllib3",
                "sha256": "0cf3cae568d36aa9576b28dfb35f11328f1cb974ca7647d9475ebb86c75ac6e3",
                "version": "2.8.0",
            },
        ],
    },
    {
        "id": "voice-piper-cuda-addon",
        "display_name": "Voice Piper CUDA Add-on",
        "package_name": "MediaHub_Voice_piper_cuda_addon_CPython312_win_amd64.zip",
        "candidate_asset": (
            'MediaHub_Voice_piper_cuda_addon_CPython312_win_amd64_'
            'DEV_UNREVIEWED.zip'
        ),
        "package_path": 'release/voice-runtime/MediaHub_Voice_piper_cu'
        'da_addon_CPython312_win_amd64_DEV_UNREVIEWED.'
        'zip',
        "package_sha256": "f96d66f42d70a308e26f626047190194ef249e488f9e33ea2a8e89d3f3d74bbe",
        "package_bytes": 1825158398,
        "package_version": "0.1.0-dev",
        "platform": "windows",
        "architecture": "x64",
        "node_targets": ["windows_compute"],
        "python_version": "3.12.10",
        "acceleration": "nvidia-cuda",
        "optional": True,
        "depends_on": ["voice-piper", "python-runtime"],
        "installation_type": "node_managed_offline_wheels",
        "system_installation": False,
        "license": "Multiple - see central catalog",
        "license_catalog": "licenses/voice-runtime/catalog.json",
        "repository": "Master0701/MediaHub_Tools",
        "release_tag": "mediahub-tools",
        "release_api": "https://api.github.com/repos/Master0701/MediaHub_Tools/releases/tags/mediahub-tools",
        "planned_download_url": "https://github.com/Master0701/MediaHub_Tools/releases/download/mediahub-tools/MediaHub_Voice_piper_cuda_addon_CPython312_win_amd64.zip",
        "rights_review": "PENDING",
        "release_ready": False,
        "allow_download": False,
        "allow_upload": False,
        "installation_enabled": False,
        "wheels": [
            {
                "bytes": 434535301,
                "filename": "nvidia_cublas_cu12-12.6.4.1-py3-none-win_amd64.whl",
                "name": "nvidia-cublas-cu12",
                "sha256": "9e4fa264f4d8a4eb0cdbd34beadc029f453b3bafae02401e999cf3d5a5af75f8",
                "version": "12.6.4.1",
            },
            {
                "bytes": 891773,
                "filename": "nvidia_cuda_runtime_cu12-12.6.77-py3-none-win_amd64.whl",
                "name": "nvidia-cuda-runtime-cu12",
                "sha256": "86c58044c824bf3c173c49a2dbc7a6c8b53cb4e4dca50068be0bf64e9dab3f7f",
                "version": "12.6.77",
            },
            {
                "bytes": 692992268,
                "filename": "nvidia_cudnn_cu12-9.10.2.21-py3-none-win_amd64.whl",
                "name": "nvidia-cudnn-cu12",
                "sha256": "c6288de7d63e6cf62988f0923f96dc339cea362decb1bf5b3141883392a7d65e",
                "version": "9.10.2.21",
            },
            {
                "bytes": 199356881,
                "filename": "nvidia_cufft_cu12-11.3.0.4-py3-none-win_amd64.whl",
                "name": "nvidia-cufft-cu12",
                "sha256": "6048ebddfb90d09d2707efb1fd78d4e3a77cb3ae4dc60e19aab6be0ece2ae464",
                "version": "11.3.0.4",
            },
            {
                "bytes": 55783873,
                "filename": "nvidia_curand_cu12-10.3.7.77-py3-none-win_amd64.whl",
                "name": "nvidia-curand-cu12",
                "sha256": "6d6d935ffba0f3d439b7cd968192ff068fafd9018dbf1b85b37261b13cfc9905",
                "version": "10.3.7.77",
            },
            {
                "bytes": 279686161,
                "filename": "onnxruntime_gpu-1.20.0-cp312-cp312-win_amd64.whl",
                "name": "onnxruntime-gpu",
                "sha256": "7b217354ce20911405b9599e73c9fbbfe63047a95289efe72f53e611cf1688af",
                "version": "1.20.0",
            },
            {
                "bytes": 161908572,
                "filename": "nvidia_nvjitlink_cu12-12.6.85-py3-none-win_amd64.whl",
                "name": "nvidia-nvjitlink-cu12",
                "sha256": "e61120e52ed675747825cdd16febc6a0730537451d867ee58bee3853b1b13d1c",
                "version": "12.6.85",
            },
        ],
    },
]


class VoiceToolError(RuntimeError):
    pass


def catalog():
    return deepcopy(PACKAGES)


def plan(*, cuda=False, wake=True):
    """Python Runtime is an existing prerequisite; no duplicate download."""
    ids = {"voice-piper"}
    if cuda:
        ids.add("voice-piper-cuda-addon")
    if wake:
        ids.add("voice-wake")
    return {
        "prerequisites": ["python-runtime"],
        "packages": [p for p in catalog() if p["id"] in ids],
    }


def _get(tool_id):
    for spec in PACKAGES:
        if spec["id"] == tool_id:
            return deepcopy(spec)
    raise VoiceToolError("Unknown Voice tool: " + str(tool_id))


def _plain(path):
    for item in (path, *path.parents):
        if os.path.lexists(item):
            info = item.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
                raise VoiceToolError("Linked path refused: " + str(item))


def _verify(path, spec):
    _plain(path)
    if not path.is_file() or path.stat().st_size != spec["package_bytes"]:
        return False
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == spec["package_sha256"]


def local_candidate(tool_id, package_folder):
    """Inspect an explicit existing candidate directory without copying or installing."""
    spec = _get(tool_id)
    path = Path(package_folder).absolute() / spec["candidate_asset"]
    return {
        "id": tool_id,
        "path": str(path),
        "verified": _verify(path, spec),
        "installation_status": "not_checked",
        "release_ready": False,
    }


def _allowed_url(url):
    parsed = urlsplit(url)
    return (
        parsed.scheme == "https"
        and parsed.hostname
        in {"github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com"}
        and parsed.username is None
        and parsed.password is None
        and parsed.port in (None, 443)
    )


class _GithubRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _allowed_url(newurl):
            raise VoiceToolError("Unexpected GitHub redirect")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open(url):
    if not _allowed_url(url):
        raise VoiceToolError("Unexpected download URL")
    return urllib.request.build_opener(_GithubRedirect()).open(
        urllib.request.Request(url, headers={"User-Agent": "MediaHub-Voice-Tools"}), timeout=60
    )


def _transfer_verified(spec, cache, opener):
    """Internal transfer primitive; caller must enforce trusted catalog policy."""
    cache = Path(cache).absolute()
    if cache == Path(cache.anchor):
        raise VoiceToolError("Volume root is not a cache")
    _plain(cache)
    name = spec["package_name"]
    if not name or Path(name).name != name or "\\" in name or "/" in name or ":" in name:
        raise VoiceToolError("Invalid asset filename")
    url = spec["planned_download_url"]
    expected_url = (
        "https://github.com/Master0701/MediaHub_Tools/releases/download/mediahub-tools/" + name
    )
    if url != expected_url:
        raise VoiceToolError("Unexpected asset URL")
    cache.mkdir(parents=True, exist_ok=True)
    target = cache / name
    _plain(target)
    if target.exists():
        if _verify(target, spec):
            return target
        raise VoiceToolError("Existing cache file differs; not overwritten")
    fd, tempname = tempfile.mkstemp(prefix=".voice-transfer-", suffix=".part", dir=cache)
    part = Path(tempname)
    try:
        with os.fdopen(fd, "wb") as out, opener(url) as stream:
            total = 0
            digest = hashlib.sha256()
            while chunk := stream.read(1024 * 1024):
                total += len(chunk)
                if total > spec["package_bytes"]:
                    raise VoiceToolError("Download too large")
                digest.update(chunk)
                out.write(chunk)
            if total != spec["package_bytes"] or digest.hexdigest() != spec["package_sha256"]:
                raise VoiceToolError("Download size or SHA256 mismatch")
        # Atomic no-overwrite publication, on the same filesystem.
        os.link(part, target)
        return target
    finally:
        part.unlink(missing_ok=True)


def download(tool_id, cache, *, confirmed=False):
    spec = _get(tool_id)
    if not (
        spec["allow_download"] is True
        and spec["release_ready"] is True
        and spec["rights_review"] == "APPROVED"
        and confirmed is True
    ):
        raise VoiceToolError("Voice runtime download blocked: review/release/confirmation pending")
    if os.name != "nt":
        raise VoiceToolError("Windows Compute Node only")
    return _transfer_verified(spec, cache, _open)
