"""Independent repository release version and optional Linux asset reuse."""

RELEASE_TAG = "v0.9.3"
# None builds Linux from the current source; otherwise reuse the exact published package.
LINUX_REUSE_TAG = "v0.9.2"  # Unveraendertes Linux/Pi-Paket.

# Exact published plugin source used by Node integration tests (not bundled).
PLUGIN_TEST_COMMIT = "b53d93702187eeb24b35dac48acfa2286b13b6b5"
