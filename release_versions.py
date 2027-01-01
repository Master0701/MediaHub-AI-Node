"""Independent repository release version and optional Linux asset reuse."""

RELEASE_TAG = "v0.9.6"
# None builds Linux from the current source; otherwise reuse the exact published package.
LINUX_REUSE_TAG = "v0.9.2"  # Unveraendertes Linux/Pi-Paket.

# Exact published plugin source used by Node integration tests (not bundled).
PLUGIN_TEST_COMMIT = "f72ff825a395e0c778b34d3795e697b4e5daeb97"
