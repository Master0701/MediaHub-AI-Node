"""Node-owned persistent key for the optional LAN OpenAI-compatible API."""

from __future__ import annotations

import hmac
import os
import secrets
import threading
from pathlib import Path


class ExternalApiKey:
    def __init__(self, runtime_dir):
        self.path = Path(runtime_dir) / "security" / "external_api.key"
        self.lock = threading.RLock()

    def _protect_windows_file(self):
        if os.name != "nt":
            self.path.chmod(0o600)
            return
        import subprocess

        # The file belongs to the logged-in Windows user. Disable inherited ACLs,
        # then grant access only to the current user and SYSTEM.
        who = subprocess.run(
            ["whoami"], capture_output=True, text=True, timeout=10, check=True
        ).stdout.strip()
        result = subprocess.run(
            ["icacls", str(self.path), "/inheritance:r", "/grant:r", who + ":(M)", "SYSTEM:(F)"],
            capture_output=True,
            timeout=10,
            check=False,
        )
        if result.returncode != 0:
            raise RuntimeError("API-Schluessel konnte nicht mit Windows-ACL geschuetzt werden")

    def get(self):
        with self.lock:
            if self.path.exists():
                value = self.path.read_text(encoding="ascii").strip()
                if len(value) != 64 or any(c not in "0123456789abcdef" for c in value):
                    raise RuntimeError("Gespeicherter API-Schluessel ist ungueltig")
                return value
            self.path.parent.mkdir(parents=True, exist_ok=True)
            value = secrets.token_hex(32)
            try:
                with self.path.open("x", encoding="ascii") as handle:
                    handle.write(value + "\n")
                self._protect_windows_file()
            except Exception:
                self.path.unlink(missing_ok=True)
                raise
            return value

    def enabled(self):
        with self.lock:
            flag = self.path.with_name("external_api.enabled")
            return flag.is_file() and flag.read_text(encoding="ascii").strip() == "1"

    def set_enabled(self, enabled):
        with self.lock:
            flag = self.path.with_name("external_api.enabled")
            if enabled:
                # Ensure the key exists and is protected before enabling access.
                self.get()
                with flag.open("w", encoding="ascii") as handle:
                    handle.write("1\n")
                original = self.path
                self.path = flag
                try:
                    self._protect_windows_file()
                finally:
                    self.path = original
            else:
                flag.unlink(missing_ok=True)
            return self.enabled()

    def verify(self, candidate):
        if not isinstance(candidate, str):
            return False
        return hmac.compare_digest(candidate, self.get())

    def rotate(self):
        with self.lock:
            value = secrets.token_hex(32)
            tmp = self.path.with_name(self.path.name + ".tmp")
            try:
                with tmp.open("x", encoding="ascii") as handle:
                    handle.write(value + "\n")
                # Restrict ACL before publishing the new key.
                original = self.path
                self.path = tmp
                try:
                    self._protect_windows_file()
                finally:
                    self.path = original
                os.replace(tmp, self.path)
            finally:
                tmp.unlink(missing_ok=True)
            return value
