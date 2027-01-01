"""Process-local, verified trust configuration for Windows Node downloads.

Do not change Windows trust stores, disable verification, or download a new CA
bundle at runtime. The Windows build pins and bundles the certifi CA file.
"""
from __future__ import annotations

import os
import ssl
from pathlib import Path

import certifi

_MANAGED_CA = "MEDIAHUB_NODE_MANAGED_CA_FILE"


def configure_download_tls() -> str:
    """Supply the bundled default unless the operator set an explicit CA file.

    A PyInstaller one-file restart extracts to a new directory. Refresh only
    the inherited path previously installed by us; never overwrite a user
    override. Standard urllib/OpenSSL checks (including hostnames) are intact.
    """
    configured = os.environ.get("SSL_CERT_FILE")
    previous = os.environ.get(_MANAGED_CA)
    if configured and configured != previous:
        return "operator CA file (unchanged)"

    path = Path(certifi.where()).resolve(strict=True)
    if not path.is_file():
        raise RuntimeError("Bundled HTTPS CA file missing")
    # Fail closed if data is absent or not a usable CA bundle.
    context = ssl.create_default_context(cafile=str(path))
    if not context.check_hostname or context.verify_mode != ssl.CERT_REQUIRED:
        raise RuntimeError("HTTPS certificate verification unavailable")
    if context.cert_store_stats()["x509_ca"] < 1:
        raise RuntimeError("Bundled HTTPS CA file is empty")

    os.environ["SSL_CERT_FILE"] = str(path)
    os.environ[_MANAGED_CA] = str(path)
    return "bundled CA (verification enabled)"
