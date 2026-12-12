from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from scripts import sync_sources


def test_real_copies_match_the_recorded_hashes() -> None:
    assert sync_sources.check() == []
    assert sync_sources.main(["--check"]) == 0


def _fake(tmp_path: Path, body: bytes) -> Path:
    target = tmp_path / "src" / "aiplatform" / "gateway.py"
    target.parent.mkdir(parents=True)
    target.write_bytes(body)
    record = {
        "stage12-gateway": {
            "repo": "x",
            "ref": "y",
            "commit": "z",
            "files": {"src/aiplatform/gateway.py": hashlib.sha256(b"original").hexdigest()},
        }
    }
    sources = tmp_path / "src" / "voicedesk" / "SOURCES.json"
    sources.parent.mkdir(parents=True)
    sources.write_text(json.dumps(record), encoding="utf-8")
    return tmp_path


def test_unchanged_copy_passes(tmp_path: Path) -> None:
    assert sync_sources.check(_fake(tmp_path, b"original")) == []


def test_edited_copy_fails(tmp_path: Path) -> None:
    assert sync_sources.check(_fake(tmp_path, b"edited")) == [
        "stage12-gateway: copied file changed: src/aiplatform/gateway.py"
    ]


def test_deleted_copy_fails(tmp_path: Path) -> None:
    root = _fake(tmp_path, b"original")
    (root / "src" / "aiplatform" / "gateway.py").unlink()
    assert "copied file missing" in sync_sources.check(root)[0]


def test_file_added_inside_a_copied_folder_fails(tmp_path: Path) -> None:
    root = _fake(tmp_path, b"original")
    (root / "src" / "aiplatform" / "extra.py").write_text("x = 1\n", encoding="utf-8")
    assert sync_sources.check(root) == ["file added inside a copied folder: src/aiplatform/extra.py"]


def test_missing_record_fails(tmp_path: Path) -> None:
    assert "SOURCES.json is missing" in sync_sources.check(tmp_path)[0]


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git (the core Docker image has none; main CI runs it)")
def test_sync_copies_from_the_pinned_commit_not_the_working_tree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    projects = tmp_path / "projects"
    source = projects / "earlier"
    (source / "src" / "pkg").mkdir(parents=True)
    (source / "src" / "pkg" / "a.py").write_text("from src.config import X\n", encoding="utf-8")
    (source / "docs").mkdir()
    (source / "docs" / "d.md").write_text("doc v1\n", encoding="utf-8")
    _git(source, "init", "-q")
    _git(source, "-c", "user.name=t", "-c", "user.email=t@example.com", "add", ".")
    _git(source, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "v1")
    _git(source, "tag", "v1")
    # A later, uncommitted edit in the working tree must not be copied.
    (source / "docs" / "d.md").write_text("doc v2 (uncommitted)\n", encoding="utf-8")
    pinned = sync_sources.Source(
        name="earlier",
        repo="earlier",
        ref="v1",
        trees=(("docs/", "data/docs/"),),
        files=(("src/pkg/a.py", "src/voicedesk/policy/a.py"),),
        rewrites=(("from src.config import", "from voicedesk.policy.config import"),),
    )
    monkeypatch.setattr(sync_sources, "SOURCES", (pinned,))
    root = tmp_path / "repo"
    record = sync_sources.sync(root, projects)
    assert (root / "data" / "docs" / "d.md").read_text(encoding="utf-8") == "doc v1\n"
    copied = (root / "src" / "voicedesk" / "policy" / "a.py").read_text(encoding="utf-8")
    assert copied.startswith("# Copied from earlier at v1") and "from voicedesk.policy.config import X" in copied
    assert set(record["earlier"]["files"]) == {"data/docs/d.md", "src/voicedesk/policy/a.py"}
    assert sync_sources.check(root) == []
