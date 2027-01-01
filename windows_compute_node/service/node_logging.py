"""Open the persistent log, or a private per-user log if access is denied."""
from __future__ import annotations

import hashlib
import logging
import os
from pathlib import Path


def open_log_handler(runtime: Path) -> tuple[logging.FileHandler, Path]:
    """Never alter ACLs or delete or truncate logs left by a previous installer."""
    path = runtime / "logs" / "compute-node.log"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        return logging.FileHandler(path, encoding="utf-8"), path
    except PermissionError:
        # Keep access private: no Everyone/Users write access to machine data.
        local = os.environ.get("LOCALAPPDATA")
        if not local or not Path(local).is_absolute():
            raise
        # Separate logs for installed and portable instances.
        key = hashlib.sha256(
            os.path.normcase(str(runtime.absolute())).encode("utf-8")
        ).hexdigest()[:16]
        fallback = Path(local) / "MediaHub" / "ComputeNode" / "logs" / key / "compute-node.log"
        fallback.parent.mkdir(parents=True, exist_ok=True)
        handler = logging.FileHandler(fallback, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s | %(levelname)s | %(message)s"))
        handler.emit(
            logging.LogRecord(
                __name__, logging.WARNING, __file__, 0,
                "Runtime log access denied; using per-user log instead: %s", (path,), None,
            )
        )
        return handler, fallback
