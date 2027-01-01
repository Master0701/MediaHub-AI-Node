import logging
import os
import ssl
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import certifi

from windows_compute_node.runtime_support import download_tls
from windows_compute_node.service import node_logging


class NodeStartupHotfixTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("SSL_CERT_FILE", None)
        os.environ.pop(download_tls._MANAGED_CA, None)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_default_bundle_and_verified_context(self):
        self.assertIn("verification enabled", download_tls.configure_download_tls())
        self.assertEqual(Path(os.environ["SSL_CERT_FILE"]), Path(certifi.where()).resolve())
        context = ssl.create_default_context()
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(context.check_hostname)
        self.assertGreater(context.cert_store_stats()["x509_ca"], 0)

    def test_explicit_environment_unchanged(self):
        os.environ["SSL_CERT_FILE"] = "operator-ca.pem"
        with patch.object(certifi, "where", side_effect=AssertionError):
            self.assertIn("operator", download_tls.configure_download_tls())
        self.assertEqual(os.environ["SSL_CERT_FILE"], "operator-ca.pem")

    def test_restarted_bundle_replaces_only_own_path(self):
        old = str(self.root / "gone" / "cacert.pem")
        os.environ["SSL_CERT_FILE"] = old
        os.environ[download_tls._MANAGED_CA] = old
        download_tls.configure_download_tls()
        self.assertNotEqual(os.environ["SSL_CERT_FILE"], old)
        self.assertEqual(os.environ["SSL_CERT_FILE"], os.environ[download_tls._MANAGED_CA])
        os.environ["SSL_CERT_FILE"] = "custom-ca.pem"
        self.assertIn("operator", download_tls.configure_download_tls())
        self.assertEqual(os.environ["SSL_CERT_FILE"], "custom-ca.pem")

    def test_missing_or_invalid_bundle_fails_closed(self):
        p = self.root / "cacert.pem"
        with patch.object(certifi, "where", return_value=str(p)):
            with self.assertRaises(FileNotFoundError):
                download_tls.configure_download_tls()
            p.write_text("invalid", encoding="utf-8")
            with self.assertRaises(ssl.SSLError):
                download_tls.configure_download_tls()
        self.assertNotIn("SSL_CERT_FILE", os.environ)

    def test_existing_log_is_appended_without_truncation(self):
        p = self.root / "logs" / "compute-node.log"
        p.parent.mkdir()
        p.write_text("old\n", encoding="utf-8")
        handler, actual = node_logging.open_log_handler(self.root)
        try:
            self.assertEqual(actual, p)
            handler.emit(logging.LogRecord("test", logging.INFO, __file__, 0, "new", (), None))
        finally:
            handler.close()
        self.assertEqual(p.read_text(encoding="utf-8"), "old\nnew\n")

    def test_permission_denied_only_falls_back_to_private_log(self):
        root = self.root / "runtime"
        root.mkdir()
        target = root / "logs" / "compute-node.log"
        target.parent.mkdir()
        target.write_text("preserved", encoding="utf-8")
        local = self.root / "user"
        local.mkdir()
        os.environ["LOCALAPPDATA"] = str(local)
        original = logging.FileHandler

        def open_log(path, *args, **kwargs):
            if path == target:
                raise PermissionError("test")
            return original(path, *args, **kwargs)

        with patch.object(logging, "FileHandler", side_effect=open_log):
            handler, actual = node_logging.open_log_handler(root)
        handler.close()
        self.assertTrue(actual.is_relative_to(local))
        self.assertIn("access denied", actual.read_text(encoding="utf-8"))
        self.assertEqual(target.read_text(encoding="utf-8"), "preserved")

    def test_no_local_appdata_fails_closed(self):
        os.environ.pop("LOCALAPPDATA", None)
        with patch.object(logging, "FileHandler", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                node_logging.open_log_handler(self.root)

    def test_unrelated_io_error_not_hidden(self):
        os.environ["LOCALAPPDATA"] = str(self.root)
        with patch.object(logging, "FileHandler", side_effect=OSError("disk full")):
            with self.assertRaisesRegex(OSError, "disk full"):
                node_logging.open_log_handler(self.root)
