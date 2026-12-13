"""Independent repository release version and optional Linux asset reuse."""

RELEASE_TAG = "v0.9.2"
# None builds Linux from the current source; otherwise reuse the exact published package.
LINUX_REUSE_TAG = None  # Einmaliger Paketbau mit korrigierter Pi-Version 0.8.27.

# Exact published plugin source used by Node integration tests (not bundled).
PLUGIN_TEST_COMMIT = "161045ce1388dc02830edb5bdc575df7e2a306ed"
