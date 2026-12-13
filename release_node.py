from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

from release_versions import LINUX_REUSE_TAG, PLUGIN_TEST_COMMIT, RELEASE_TAG

ROOT = Path(__file__).resolve().parent
PLUGIN_TEST_REPOSITORY = "https://github.com/Master0701/MediaHub_Plugins.git"

PENDING = ROOT / "RELEASE_NOTES_PENDING.md"
RELEASE_DIR = ROOT / "release"

AI_VERSION_FILE = ROOT / "app" / "version.py"
WINDOWS_VERSION_FILE = ROOT / "windows_compute_node" / "version.py"

LINUX_RELEASE_SCRIPT = ROOT / "release.py"
WINDOWS_BUILD_SCRIPT = ROOT / "windows_compute_node" / "build_tools" / "build_windows.py"
WINDOWS_INSTALLER_SCRIPT = ROOT / "windows_compute_node" / "build_tools" / "build_installer.py"

ALLOWED_RELEASE_FILES = {
    ".gitignore",
    "CHANGELOG.md",
    "DEVELOPMENT_STATUS.md",
    "LICENSE",
    "README.md",
    "RELEASE_CHECKLIST.md",
    "RELEASE_NOTES.md",
    "RELEASE_NOTES_PENDING.md",
    "REPOSITORY_SETUP.md",
    "SECURITY.md",
    "THIRD_PARTY_LICENSES.md",
    "install.sh",
    "pyproject.toml",
    "release.py",
    "release_node.cmd",
    "release_node.ps1",
    "release_node.py",
    "release_versions.py",
    "requirements.txt",
    "requirements-dev.txt",
}

ALLOWED_RELEASE_ROOTS = (
    ".github/",
    "app/",
    "docs/",
    "examples/",
    "licenses/",
    "migrations/",
    "scripts/",
    "shared/",
    "tests/",
    "windows_compute_node/",
)


SKIP_BUILD_TESTS = False


class ReleaseError(RuntimeError):
    pass


def run(
    *args: str,
    capture: bool = False,
) -> str:
    print("> " + " ".join(args))

    result = subprocess.run(
        args,
        cwd=ROOT,
        check=True,
        text=True,
        capture_output=capture,
    )

    if not capture:
        return ""

    return result.stdout.rstrip("\r\n")


def git(
    *args: str,
    capture: bool = False,
) -> str:
    return run(
        "git",
        *args,
        capture=capture,
    )


def prepare_plugin_test_sources(destination: Path) -> None:
    """Fetch the pinned test source tree, outside the Node repository."""
    destination = destination.resolve()
    if destination.exists():
        raise ReleaseError(f"Test-Checkout existiert bereits: {destination}")
    git("clone", "--no-checkout", PLUGIN_TEST_REPOSITORY, str(destination))
    git("-C", str(destination), "checkout", "--detach", PLUGIN_TEST_COMMIT)
    actual = git("-C", str(destination), "rev-parse", "HEAD", capture=True)
    if actual != PLUGIN_TEST_COMMIT:
        raise ReleaseError("Plugin-Testcommit stimmt nicht mit release_versions.py überein.")
    for path in (
        "ai_node_plugins/voice_assistant/plugin.py",
        "ai_node_plugins/gliner/runtime_manager.py",
    ):
        if not (destination / path).is_file():
            raise ReleaseError(f"Erforderliche Plugin-Testquelle fehlt: {path}")


def read_python_constant(
    path: Path,
    constant_name: str,
) -> str:
    if not path.is_file():
        raise ReleaseError(f"Versionsdatei fehlt: {path.relative_to(ROOT)}")

    namespace: dict[str, object] = {}

    exec(
        compile(
            path.read_text(
                encoding="utf-8-sig",
            ),
            str(path),
            "exec",
        ),
        {},
        namespace,
    )

    value = namespace.get(constant_name)

    if not isinstance(value, str):
        raise ReleaseError(f"{constant_name} fehlt in {path.relative_to(ROOT)}.")

    value = value.strip()

    if not value:
        raise ReleaseError(f"{constant_name} ist leer.")

    return value


def read_ai_version() -> str:
    return read_python_constant(
        AI_VERSION_FILE,
        "APP_VERSION",
    )


def read_windows_version() -> str:
    return read_python_constant(
        WINDOWS_VERSION_FILE,
        "WINDOWS_COMPUTE_NODE_VERSION",
    )


def create_pending_release_notes(
    tag: str,
    ai_version: str,
    windows_version: str,
) -> None:
    content = (
        f"# MediaHub-AI-Node {tag}\n"
        "\n"
        f"## MediaHub-AI-Node {ai_version}\n"
        "\n"
        "- Änderungen für Raspberry Pi / Linux ergänzen.\n"
        "\n"
        f"## Windows Compute Node {windows_version}\n"
        "\n"
        "- Änderungen für Windows Compute Node ergänzen.\n"
    )

    PENDING.write_text(
        content,
        encoding="utf-8",
        newline="\n",
    )

    print("")
    print("[VORBEREITET] RELEASE_NOTES_PENDING.md wurde neu erstellt.")
    print("")
    print(content)

    raise ReleaseError(
        "Release-Notizen wurden vorbereitet. "
        "Bitte RELEASE_NOTES_PENDING.md prüfen und "
        "die Platzhalter durch die echten Änderungen "
        "ersetzen. Danach den Release-Assistenten "
        "erneut starten."
    )


def infer_tag(
    text: str,
    ai_version: str,
) -> str:
    patterns = (
        r"^#\s+MediaHub-AI-Node\s+v?(\d+\.\d+\.\d+)\b",
        r"^#\s+MediaHub AI Node\s+v?(\d+\.\d+\.\d+)\b",
    )

    for pattern in patterns:
        match = re.search(
            pattern,
            text,
            flags=re.MULTILINE | re.IGNORECASE,
        )

        if match:
            return "v" + match.group(1)

    return RELEASE_TAG


def validate_release_notes(
    text: str,
    tag: str,
    ai_version: str,
    windows_version: str,
) -> None:
    if not text.strip():
        raise ReleaseError("RELEASE_NOTES_PENDING.md ist leer.")

    if "\ufffd" in text:
        raise ReleaseError("RELEASE_NOTES_PENDING.md enthält beschädigte Unicode-Zeichen.")

    expected_tag = RELEASE_TAG

    if tag != expected_tag:
        raise ReleaseError(
            f"Tag {tag} stimmt nicht mit der Repository-Release-Version {expected_tag} überein."
        )

    if ai_version not in text:
        raise ReleaseError(
            f"Die aktuelle AI-Node-Version {ai_version} fehlt in RELEASE_NOTES_PENDING.md."
        )

    if windows_version not in text:
        raise ReleaseError(
            "Die aktuelle Windows-Compute-Node-Version "
            f"{windows_version} fehlt in "
            "RELEASE_NOTES_PENDING.md."
        )


def normalize_status_path(
    raw: str,
) -> str:
    path = raw.replace("\\", "/").strip()

    if " -> " in path:
        path = path.split(" -> ", 1)[1]

    if path.startswith('"') and path.endswith('"'):
        path = path[1:-1]

    return path


def is_local_backup_path(path: str) -> bool:
    normalized = normalize_status_path(path)
    return (
        normalized == "backup"
        or normalized.startswith("backup/")
        or (normalized.startswith("tests/") and ".bak" in Path(normalized).name)
    )


def is_allowed_release_path(
    path: str,
) -> bool:
    normalized = normalize_status_path(path)

    return normalized in ALLOWED_RELEASE_FILES or any(
        normalized.startswith(root) for root in ALLOWED_RELEASE_ROOTS
    )


def worktree_entries() -> list[tuple[str, str]]:
    output = git(
        "status",
        "--porcelain=v1",
        "--untracked-files=all",
        "-z",
        capture=True,
    )

    if not output:
        return []

    entries: list[tuple[str, str]] = []
    items = output.split("\0")

    index = 0

    while index < len(items):
        item = items[index]

        if not item:
            index += 1
            continue

        status = item[:2]
        path = item[3:]

        if status[0] in {"R", "C"}:
            index += 1

            if index < len(items):
                path = items[index]

        entries.append(
            (
                status,
                normalize_status_path(path),
            )
        )

        index += 1

    return entries


def release_worktree_entries() -> list[tuple[str, str]]:
    return [
        (status, path)
        for status, path in worktree_entries()
        if not (status == "??" and is_local_backup_path(path))
    ]


def ensure_no_pre_staged_changes() -> None:
    entries = worktree_entries()

    staged = [f"{status} {path}" for status, path in entries if status != "??" and status[0] != " "]

    if staged:
        raise ReleaseError(
            "Vor dem Release sind bereits Dateien "
            "im Git-Index gestagt. "
            "Der Release-Assistent übernimmt keine "
            "vorher gestagten Änderungen:\n" + "\n".join(staged)
        )

    print("[OK] Keine vorher gestagten Änderungen vorhanden.")


def validate_release_worktree() -> None:
    entries = release_worktree_entries()

    unexpected = [
        f"{status} {path}" for status, path in entries if not is_allowed_release_path(path)
    ]

    if unexpected:
        raise ReleaseError(
            "Unerwartete Dateien im Arbeitsbaum. Release wurde gestoppt:\n" + "\n".join(unexpected)
        )

    if entries:
        print("")
        print("Offene zulässige Release-Änderungen:")

        for status, path in entries:
            print(f"  {status} {path}")

        return

    print("[OK] Keine offenen Projektaenderungen vor dem Release.")


def ensure_branch() -> None:
    branch = git(
        "branch",
        "--show-current",
        capture=True,
    )

    if branch != "main":
        raise ReleaseError(
            f"Release ist nur von main erlaubt. Aktueller Branch: {branch or '<detached>'}"
        )


def ensure_remote_is_current() -> None:
    print("")
    print("===== Git-Remote prüfen =====")

    git(
        "fetch",
        "origin",
        "main",
    )

    local = git(
        "rev-parse",
        "HEAD",
        capture=True,
    )

    remote = git(
        "rev-parse",
        "origin/main",
        capture=True,
    )

    if local == remote:
        print("[OK] Lokales HEAD entspricht origin/main.")
        return

    merge_base = git(
        "merge-base",
        "HEAD",
        "origin/main",
        capture=True,
    )

    if merge_base == remote:
        print("[OK] Lokaler Branch enthält noch nicht gepushte Änderungen.")
        return

    raise ReleaseError(
        "Lokaler main und origin/main sind auseinandergelaufen. Release wurde gestoppt."
    )


def run_checks(
    skip_tests: bool,
) -> None:
    print("")
    print("===== Prüfungen =====")

    run(
        sys.executable,
        "scripts/check_third_party_licenses.py",
    )

    if skip_tests:
        print("[SKIP] Syntax, Tests und Ruff wurden übersprungen.")
        return

    run(
        sys.executable,
        "-m",
        "compileall",
        "-q",
        "-x",
        r"windows_compute_node[/\\]runtime[/\\]",
        "app",
        "tests",
        "windows_compute_node",
    )

    run(
        sys.executable,
        "-m",
        "pytest",
    )

    run(
        sys.executable,
        "-m",
        "ruff",
        "check",
        "--extend-exclude",
        "backup,windows_compute_node/runtime",
        ".",
    )

    run(
        "git",
        "diff",
        "--check",
    )


def build_all() -> None:
    print("")
    if LINUX_REUSE_TAG:
        print("===== Linux / Raspberry Pi: Originalpaket übernehmen =====")
        name = f"MediaHub-AI-Node_v{read_ai_version()}.zip"
        RELEASE_DIR.mkdir(parents=True, exist_ok=True)
        run(
            "gh",
            "release",
            "download",
            LINUX_REUSE_TAG,
            "--repo",
            "Master0701/MediaHub-AI-Node",
            "--dir",
            str(RELEASE_DIR),
            "--pattern",
            name,
            "--pattern",
            name + ".sha256",
            "--clobber",
        )
        verify_checksum(RELEASE_DIR / name)
    else:
        print("===== Linux / Raspberry Pi bauen =====")

        linux_command = [
            sys.executable,
            str(LINUX_RELEASE_SCRIPT),
        ]

        if SKIP_BUILD_TESTS:
            linux_command.append("--skip-tests")

        run(
            *linux_command,
        )

    print("")
    print("===== Windows Portable bauen =====")

    run(
        sys.executable,
        str(WINDOWS_BUILD_SCRIPT),
    )

    print("")
    print("===== Windows Setup bauen =====")

    run(
        sys.executable,
        str(WINDOWS_INSTALLER_SCRIPT),
    )


def sha256_file(
    path: Path,
) -> str:
    digest = hashlib.sha256()

    with path.open("rb") as handle:
        for block in iter(
            lambda: handle.read(1024 * 1024),
            b"",
        ):
            digest.update(block)

    return digest.hexdigest()


def verify_checksum(
    artifact: Path,
) -> None:
    checksum_file = Path(str(artifact) + ".sha256")

    if not checksum_file.is_file():
        raise ReleaseError(f"SHA256-Datei fehlt: {checksum_file.relative_to(ROOT)}")

    content = checksum_file.read_text(
        encoding="utf-8",
    ).strip()

    expected = sha256_file(
        artifact,
    )

    if not content.startswith(expected):
        raise ReleaseError(f"SHA256 stimmt nicht für {artifact.name}.")


def verify_artifacts(
    ai_version: str,
    windows_version: str,
) -> None:
    print("")
    print("===== Release-Artefakte prüfen =====")

    linux_zip = RELEASE_DIR / f"MediaHub-AI-Node_v{ai_version}.zip"

    windows_dir = RELEASE_DIR / "windows_compute_node"

    portable = windows_dir / (f"MediaHub-Compute-Node_v{windows_version}_Windows_x64.zip")

    setup = windows_dir / (f"MediaHub-Compute-Node_Setup_v{windows_version}.exe")

    artifacts = (
        linux_zip,
        portable,
        setup,
    )

    for artifact in artifacts:
        if not artifact.is_file():
            raise ReleaseError(f"Release-Artefakt fehlt: {artifact.relative_to(ROOT)}")

        if artifact.stat().st_size <= 0:
            raise ReleaseError(f"Release-Artefakt ist leer: {artifact.relative_to(ROOT)}")

        verify_checksum(
            artifact,
        )

        print(f"[OK] {artifact.relative_to(ROOT)}")

        print(f"[OK] {Path(str(artifact) + '.sha256').relative_to(ROOT)}")


def file_fingerprint(
    path: str,
) -> str:
    target = ROOT / path

    if not target.exists():
        return "<missing>"

    if target.is_dir():
        return "<directory>"

    digest = hashlib.sha256()

    with target.open("rb") as handle:
        for block in iter(
            lambda: handle.read(1024 * 1024),
            b"",
        ):
            digest.update(block)

    return digest.hexdigest()


def snapshot_release_paths(
    paths: set[str],
) -> dict[str, str]:
    return {path: file_fingerprint(path) for path in sorted(paths)}


def ensure_initial_paths_unchanged(
    initial_fingerprints: dict[str, str],
) -> None:
    changed = []

    for path, original in initial_fingerprints.items():
        current = file_fingerprint(path)

        if current != original:
            changed.append(path)

    if changed:
        raise ReleaseError(
            "Bereits beim Start vorhandene Release-Dateien "
            "wurden während des Release-Laufs verändert. "
            "Möglicherweise arbeitet ein anderer Prozess "
            "oder ein anderes Fenster am Repository.\n"
            "Release wurde aus Sicherheitsgründen gestoppt:\n" + "\n".join(changed)
        )

    print("[OK] Keine parallelen Änderungen an den ursprünglichen Release-Dateien erkannt.")


def stage_release_changes(
    initial_paths: set[str],
    initial_fingerprints: dict[str, str],
) -> list[str]:
    print("")
    print("===== Release-Dateien stagen =====")

    ensure_no_pre_staged_changes()

    ensure_initial_paths_unchanged(
        initial_fingerprints,
    )

    current_entries = release_worktree_entries()
    current_paths = {path for _status, path in current_entries}

    new_paths = sorted(current_paths - initial_paths)

    if new_paths:
        raise ReleaseError(
            "Während des Release-Laufs sind neue "
            "Änderungen aufgetaucht. "
            "Aus Sicherheitsgründen wurde gestoppt:\n" + "\n".join(new_paths)
        )

    paths_to_stage = sorted(initial_paths & current_paths)

    if paths_to_stage:
        git(
            "add",
            "-A",
            "--",
            *paths_to_stage,
        )

    staged_output = git(
        "diff",
        "--cached",
        "--name-only",
        "-z",
        capture=True,
    )

    staged = [normalize_status_path(item) for item in staged_output.split("\0") if item.strip()]

    unexpected = [path for path in staged if not is_allowed_release_path(path)]

    if unexpected:
        git(
            "restore",
            "--staged",
            "--",
            *unexpected,
        )

        raise ReleaseError(
            "Unerwartete Dateien wurden aus dem Release-Commit entfernt:\n" + "\n".join(unexpected)
        )

    return staged


def commit_release_changes(
    tag: str,
    initial_paths: set[str],
    initial_fingerprints: dict[str, str],
) -> None:
    staged = stage_release_changes(
        initial_paths,
        initial_fingerprints,
    )

    if not staged:
        print("Keine Quellcode- oder Release-Änderungen zu committen.")
        return

    print("")
    print("Dateien im Release-Commit:")

    for path in staged:
        print(f"  - {path}")

    git(
        "commit",
        "-m",
        f"Prepare MediaHub-AI-Node {tag} release",
    )


def ensure_clean_before_publish() -> None:
    entries = release_worktree_entries()

    if entries:
        details = "\n".join(f"{status} {path}" for status, path in entries)
        raise ReleaseError(
            "Der Release-Arbeitsbaum enthält nach dem Commit noch Änderungen:\n" + details
        )

    print("[OK] Keine offenen Release-Änderungen nach dem Commit.")


def ensure_tag_is_free(
    tag: str,
) -> None:
    local = git(
        "tag",
        "--list",
        tag,
        capture=True,
    )

    if local:
        raise ReleaseError(f"Der Tag {tag} existiert lokal bereits.")

    remote = git(
        "ls-remote",
        "--tags",
        "origin",
        f"refs/tags/{tag}",
        capture=True,
    )

    if remote:
        raise ReleaseError(f"Der Tag {tag} existiert auf origin bereits.")


def failed_tag_ref(tag: str, expected_commit: str) -> str:
    """Permit an explicit recovery only for an unpublished, unchanged tag."""
    if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", tag) or not re.fullmatch(
        r"[0-9a-f]{40}", expected_commit
    ):
        raise ReleaseError("Retry benötigt einen regulären Tag und den vollständigen alten Commit.")
    origin = git("remote", "get-url", "origin", capture=True)
    if origin not in (
        "https://github.com/Master0701/MediaHub-AI-Node.git",
        "https://github.com/Master0701/MediaHub-AI-Node",
        "git@github.com:Master0701/MediaHub-AI-Node.git",
    ):
        raise ReleaseError("Retry nur für das vorgesehene AI-Node-Repository.")
    ref = f"refs/tags/{tag}"
    lines = git("ls-remote", "--tags", "origin", ref, ref + "^{}", capture=True)
    refs = {name: sha for sha, name in (line.split() for line in lines.splitlines())}
    old = refs.get(ref)
    if not old or refs.get(ref + "^{}", old) != expected_commit:
        raise ReleaseError(
            "Remote-Tag fehlt oder zeigt nicht auf den angegebenen fehlgeschlagenen Commit."
        )
    if (
        git("rev-parse", ref, capture=True) != old
        or git("rev-list", "-n", "1", tag, capture=True) != expected_commit
    ):
        raise ReleaseError("Lokaler und entfernter Tag stimmen nicht überein.")
    if git("branch", "--show-current", capture=True) != "main":
        raise ReleaseError("Retry benötigt den main-Branch.")
    git("merge-base", "--is-ancestor", expected_commit, "HEAD")
    # A missing release is meaningful only if the repository itself is accessible.
    base = "https://api.github.com/repos/Master0701/MediaHub-AI-Node"
    headers = {"User-Agent": "MediaHub-Release-Assistent", "Accept": "application/vnd.github+json"}
    with urllib.request.urlopen(
        urllib.request.Request(base, headers=headers), timeout=30
    ) as response:
        if json.load(response).get("full_name", "").lower() != "master0701/mediahub-ai-node":
            raise ReleaseError("GitHub-Repository nicht eindeutig bestätigt.")
    try:
        with urllib.request.urlopen(
            urllib.request.Request(base + "/releases/tags/" + tag, headers=headers), timeout=30
        ):
            raise ReleaseError("Bereits veröffentlichter Release bleibt unverändert.")
    except urllib.error.HTTPError as exc:
        if exc.code != 404:
            raise
    return old


def publish_failed_tag(tag: str, expected_commit: str, original_ref: str) -> None:
    old = failed_tag_ref(tag, expected_commit)
    if old != original_ref:
        raise ReleaseError("Tag wurde während der Prüfung verändert.")
    ref = f"refs/tags/{tag}"
    # No remote deletion. Atomic, leased push protects against concurrent tag changes.
    run("git", "tag", "-f", "-a", tag, "-m", f"MediaHub-AI-Node {tag}")
    new = git("rev-parse", ref, capture=True)
    try:
        git(
            "push", "--atomic", f"--force-with-lease={ref}:{old}",
            "origin", "HEAD:refs/heads/main", f"{ref}:{ref}",
        )
    except Exception:
        git("update-ref", ref, old, new)
        raise
    tagged = git("rev-list", "-n", "1", tag, capture=True)
    if tagged != git("rev-parse", "HEAD", capture=True):
        raise ReleaseError(f"Tag {tag} zeigt nicht auf HEAD.")
    print(f"Release {tag} wurde erneut angestoßen.")


def show_release_summary(
    tag: str,
    ai_version: str,
    windows_version: str,
    pending_text: str,
) -> None:
    print("")
    print("=" * 68)
    print("LETZTE RELEASE-KONTROLLE")
    print("=" * 68)
    print(f"Release-Tag:              {tag}")
    print(f"Pi/Linux AI Node:         {ai_version}")
    print(f"Windows Compute Node:     {windows_version}")
    print("")
    print("===== RELEASE-NOTIZEN =====")
    print("")
    print(pending_text.rstrip())
    print("")
    print("=" * 68)


def publish(
    tag: str,
) -> None:
    print("")
    print("===== Veröffentlichung =====")

    git(
        "push",
        "origin",
        "main",
    )

    head = git(
        "rev-parse",
        "HEAD",
        capture=True,
    )

    remote = git(
        "rev-parse",
        "origin/main",
        capture=True,
    )

    if head != remote:
        raise ReleaseError("origin/main zeigt nach dem Push nicht auf HEAD.")

    print("")
    print("===== Tag unmittelbar vor Veröffentlichung prüfen =====")

    ensure_tag_is_free(
        tag,
    )

    git(
        "tag",
        "-a",
        tag,
        "-m",
        f"MediaHub-AI-Node {tag}",
    )

    git(
        "push",
        "origin",
        tag,
    )

    tagged = git(
        "rev-list",
        "-n",
        "1",
        tag,
        capture=True,
    )

    if head != tagged:
        raise ReleaseError(f"Tag {tag} zeigt nicht auf HEAD.")

    print(f"Release {tag} wurde erfolgreich angestoßen.")


def main() -> int:
    parser = argparse.ArgumentParser(description=("MediaHub-AI-Node Release-Assistent"))

    parser.add_argument(
        "--tag",
        help="Release-Tag, z. B. v0.8.20",
    )

    parser.add_argument(
        "--skip-tests",
        action="store_true",
    )

    parser.add_argument(
        "--no-push",
        action="store_true",
    )

    parser.add_argument(
        "--yes",
        action="store_true",
    )

    parser.add_argument(
        "--retry-failed-tag",
        metavar="OLD_COMMIT",
        help="Fehlgeschlagenen unveröffentlichten Tag gezielt wiederaufnehmen",
    )

    args = parser.parse_args()

    global SKIP_BUILD_TESTS
    SKIP_BUILD_TESTS = args.skip_tests

    print("")
    print("=" * 68)
    print("MediaHub-AI-Node Release-Assistent")
    print("=" * 68)

    # Validate Voice pins and exclude private assets; document open rights separately.
    run(sys.executable, "scripts/check_voice_release_gate.py")
    ensure_branch()
    ensure_remote_is_current()
    ensure_no_pre_staged_changes()
    validate_release_worktree()

    initial_entries = release_worktree_entries()
    initial_paths = {path for _status, path in initial_entries}

    initial_fingerprints = snapshot_release_paths(
        initial_paths,
    )

    ai_version = read_ai_version()
    windows_version = read_windows_version()

    if args.tag:
        tag = args.tag
    else:
        tag = RELEASE_TAG

    if not tag.startswith("v"):
        tag = "v" + tag

    expected_tag = RELEASE_TAG

    if tag != expected_tag:
        raise ReleaseError(
            f"Tag {tag} stimmt nicht mit der "
            f"Repository-Release-Version {expected_tag} überein. "
            "Bitte zuerst release_versions.py auf die "
            "gewünschte Release-Version setzen."
        )

    retry_ref = (
        failed_tag_ref(tag, args.retry_failed_tag) if args.retry_failed_tag else None
    )
    if retry_ref is None:
        ensure_tag_is_free(tag)

    if not PENDING.is_file():
        create_pending_release_notes(
            tag,
            ai_version,
            windows_version,
        )

    pending_text = PENDING.read_text(
        encoding="utf-8",
    )

    validate_release_notes(
        pending_text,
        tag,
        ai_version,
        windows_version,
    )

    print("")
    print(f"AI-Node Release:        {tag}")
    print(f"AI-Node Version:        {ai_version}")
    print(f"Windows Compute Node:   {windows_version}")

    if args.skip_tests:
        run_checks(skip_tests=True)
        build_all()
    else:
        # Use the same committed source snapshot as CI, never a developer's dirty tree.
        with tempfile.TemporaryDirectory(prefix="mediahub-node-plugin-tests-") as temporary:
            sources = Path(temporary) / "MediaHub-Plugins"
            prepare_plugin_test_sources(sources)
            previous = os.environ.get("MEDIAHUB_PLUGINS_SOURCE")
            os.environ["MEDIAHUB_PLUGINS_SOURCE"] = str(sources)
            try:
                run_checks(skip_tests=False)
                build_all()
            finally:
                if previous is None:
                    os.environ.pop("MEDIAHUB_PLUGINS_SOURCE", None)
                else:
                    os.environ["MEDIAHUB_PLUGINS_SOURCE"] = previous

    verify_artifacts(
        ai_version,
        windows_version,
    )

    run(
        sys.executable,
        "scripts/check_voice_release_gate.py",
        "--assets",
        str(RELEASE_DIR / "windows_compute_node"),
    )
    commit_release_changes(
        tag,
        initial_paths,
        initial_fingerprints,
    )

    ensure_clean_before_publish()

    show_release_summary(
        tag,
        ai_version,
        windows_version,
        pending_text,
    )

    if args.no_push:
        print("")
        print("Lokaler Release-Lauf abgeschlossen (--no-push).")
        return 0

    if not args.yes:
        print("")

        answer = input(f"Release {tag} jetzt veröffentlichen? Zum Bestätigen RELEASE eingeben: ")

        if answer.strip() != "RELEASE":
            raise ReleaseError("Veröffentlichung wurde nicht bestätigt.")

    if retry_ref is not None:
        publish_failed_tag(tag, args.retry_failed_tag, retry_ref)
    else:
        publish(tag)

    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())

    except subprocess.CalledProcessError as exc:
        print(
            f"\nFEHLER: Befehl fehlgeschlagen ({exc.returncode}).",
            file=sys.stderr,
        )

        raise SystemExit(exc.returncode)

    except KeyboardInterrupt:
        print(
            "\nAbgebrochen.",
            file=sys.stderr,
        )

        raise SystemExit(130)

    except Exception as exc:
        print(
            f"\nFEHLER: {exc}",
            file=sys.stderr,
        )

        raise SystemExit(1)
