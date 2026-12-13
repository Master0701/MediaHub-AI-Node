"""Exercise the shared test checkout and guarded recovery with local Git repositories."""

from __future__ import annotations

import io
import json
import subprocess
import urllib.error
from pathlib import Path

import pytest

import release_node as release


def git_at(root: Path, *args: str) -> str:
    return subprocess.check_output(
        ["git", "-C", str(root), *args], text=True, stderr=subprocess.STDOUT
    ).strip()


def init_repo(root: Path) -> None:
    root.mkdir()
    git_at(root, "init", "-b", "main")
    git_at(root, "config", "user.name", "MediaHub Test")
    git_at(root, "config", "user.email", "test@example.invalid")


def commit_file(root: Path, filename: str, content: str) -> str:
    p = root / filename
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")
    git_at(root, "add", "--", filename)
    git_at(root, "commit", "-m", "Test source update")
    return git_at(root, "rev-parse", "HEAD")


def test_prepare_plugin_sources_uses_pinned_commit(tmp_path, monkeypatch):
    source = tmp_path / "plugins"
    init_repo(source)
    voice = "ai_node_plugins/voice_assistant/plugin.py"
    gliner = "ai_node_plugins/gliner/runtime_manager.py"
    commit_file(source, voice, "original")
    pin = commit_file(source, gliner, "original")
    commit_file(source, voice, "later development")
    monkeypatch.setattr(release, "PLUGIN_TEST_REPOSITORY", str(source))
    monkeypatch.setattr(release, "PLUGIN_TEST_COMMIT", pin)
    destination = tmp_path / "isolated"
    release.prepare_plugin_test_sources(destination)
    assert git_at(destination, "rev-parse", "HEAD") == pin
    assert (destination / voice).read_text(encoding="utf-8") == "original"
    assert (source / voice).read_text(encoding="utf-8") == "later development"


def test_prepare_plugin_sources_rejects_missing_sources(tmp_path, monkeypatch):
    source = tmp_path / "plugins"
    init_repo(source)
    pin = commit_file(source, "README.md", "missing plugin")
    monkeypatch.setattr(release, "PLUGIN_TEST_REPOSITORY", str(source))
    monkeypatch.setattr(release, "PLUGIN_TEST_COMMIT", pin)
    with pytest.raises(release.ReleaseError, match="Plugin-Testquelle fehlt"):
        release.prepare_plugin_test_sources(tmp_path / "isolated")


@pytest.mark.parametrize("published", [False, True])
def test_failed_tag_recovery_requires_unpublished_release(monkeypatch, published):
    tag = "v0.9.2"
    commit = "1" * 40
    old = "2" * 40
    ref = f"refs/tags/{tag}"
    responses = {
        ("remote", "get-url", "origin"): "https://github.com/Master0701/MediaHub-AI-Node.git",
        ("ls-remote", "--tags", "origin", ref, ref + "^{}"): (
            f"{old}\t{ref}\n{commit}\t{ref}^{{}}"
        ),
        ("rev-parse", ref): old,
        ("rev-list", "-n", "1", tag): commit,
        ("branch", "--show-current"): "main",
        ("merge-base", "--is-ancestor", commit, "HEAD"): "",
    }

    def fake_git(*args, capture=False):
        return responses[args]

    def fake_urlopen(request, timeout):
        if "/releases/tags/" not in request.full_url:
            return io.BytesIO(json.dumps({
                "full_name": "Master0701/MediaHub-AI-Node"
            }).encode())
        if published:
            return io.BytesIO(b"{}")
        raise urllib.error.HTTPError(request.full_url, 404, "Not Found", {}, None)

    monkeypatch.setattr(release, "git", fake_git)
    monkeypatch.setattr(release.urllib.request, "urlopen", fake_urlopen)
    if published:
        with pytest.raises(release.ReleaseError, match="Bereits veröffentlicht"):
            release.failed_tag_ref(tag, commit)
    else:
        assert release.failed_tag_ref(tag, commit) == old
        with pytest.raises(release.ReleaseError, match="Remote-Tag"):
            release.failed_tag_ref(tag, "3" * 40)


def test_recovery_atomic_push_and_tag_target(tmp_path, monkeypatch):
    local = tmp_path / "node"
    remote = tmp_path / "remote.git"
    init_repo(local)
    subprocess.run(["git", "init", "--bare", str(remote)], check=True)
    original_commit = commit_file(local, "README.md", "original")
    tag = "v0.9.2"
    ref = f"refs/tags/{tag}"
    git_at(local, "tag", "-a", tag, "-m", "Failed release")
    original_ref = git_at(local, "rev-parse", ref)
    git_at(local, "remote", "add", "origin", str(remote))
    git_at(local, "push", "origin", "main", tag)
    new_commit = commit_file(local, "README.md", "repaired")
    monkeypatch.setattr(release, "ROOT", local)
    # The API and tag guards are independently covered above; here Git is real.
    monkeypatch.setattr(release, "failed_tag_ref", lambda *_: original_ref)
    release.publish_failed_tag(tag, original_commit, original_ref)
    assert git_at(remote, "rev-list", "-n", "1", tag) == new_commit
    assert git_at(remote, "rev-parse", "refs/heads/main") == new_commit


def test_recovery_stale_lease_leaves_remote_main_unchanged(tmp_path, monkeypatch):
    local = tmp_path / "node"
    remote = tmp_path / "remote.git"
    init_repo(local)
    subprocess.run(["git", "init", "--bare", str(remote)], check=True)
    original_commit = commit_file(local, "README.md", "original")
    tag = "v0.9.2"
    ref = f"refs/tags/{tag}"
    git_at(local, "tag", "-a", tag, "-m", "Failed release")
    original_ref = git_at(local, "rev-parse", ref)
    git_at(local, "remote", "add", "origin", str(remote))
    git_at(local, "push", "origin", "main", tag)
    commit_file(local, "README.md", "repaired")
    git_at(local, "tag", "-f", "-a", tag, "-m", "Concurrent update")
    concurrent_ref = git_at(local, "rev-parse", ref)
    git_at(local, "push", "--force", "origin", tag)
    git_at(local, "update-ref", ref, original_ref)
    monkeypatch.setattr(release, "ROOT", local)
    monkeypatch.setattr(release, "failed_tag_ref", lambda *_: original_ref)
    with pytest.raises(subprocess.CalledProcessError):
        release.publish_failed_tag(tag, original_commit, original_ref)
    assert git_at(remote, "rev-parse", "refs/heads/main") == original_commit
    assert git_at(remote, "rev-parse", ref) == concurrent_ref
    assert git_at(local, "rev-parse", ref) == original_ref
