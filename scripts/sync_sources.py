"""Copy reused code and documents from earlier stages at pinned commits, and check the copies.

    python scripts/sync_sources.py            # re-copy everything at the pinned commits (src/voicedesk/SOURCES.json)
    python scripts/sync_sources.py --check    # exit 1 if any copied file changed since the last sync (CI)

Two sources, both read from git history (`git show <commit>:<path>`), never from a working tree:

* Stage 12 gateway: every file under `src/aiplatform/` of `stage12-ai-platform`, unchanged, into `src/aiplatform/`.
  Stage 20 calls it only through `voicedesk.model.ModelClient` (decision 2).
* Stage 1 knowledge: `src/retrieve.py` and `src/ingest.py` of `hotel-ops-assistant` into `src/voicedesk/policy/`
  (only the two import lines rewritten, as Stage 2 did), and its synthetic documents into `data/policy/raw/`.

The earlier repositories are never modified. The check needs no access to them: it compares the files here with
the hashes recorded at the last sync.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SOURCES_FILE = ROOT / "src" / "voicedesk" / "SOURCES.json"
PROJECTS = ROOT.parent


@dataclass(frozen=True)
class Source:
    name: str
    repo: str
    ref: str
    # (path prefix in the source repo, destination folder here); a file maps by its path after the prefix.
    trees: tuple[tuple[str, str], ...]
    # Single files: source path -> destination path.
    files: tuple[tuple[str, str], ...] = ()
    rewrites: tuple[tuple[str, str], ...] = ()


SOURCES = (
    Source(
        name="stage12-gateway",
        repo="stage12-ai-platform",
        ref="efd713d",
        trees=(("src/aiplatform/", "src/aiplatform/"),),
        files=(("config/models.live.toml", "config/stage12/models.live.toml"),),
    ),
    Source(
        name="stage1-knowledge",
        repo="hotel-ops-assistant",
        ref="v1.6.0",
        trees=(("data/raw/", "data/policy/raw/"),),
        files=(
            ("src/retrieve.py", "src/voicedesk/policy/retrieve.py"),
            ("src/ingest.py", "src/voicedesk/policy/ingest.py"),
            # Manager/safety rules quoted from the documents, numeric grounding and PII redaction (Stage 1 v1.6.0).
            ("src/escalation.py", "src/voicedesk/policy/escalation.py"),
            ("src/grounding.py", "src/voicedesk/policy/grounding.py"),
            ("src/pii.py", "src/voicedesk/policy/pii.py"),
        ),
        rewrites=(
            ("from src.config import", "from voicedesk.policy.config import"),
            ("from src.ingest import", "from voicedesk.policy.ingest import"),
            ("from src.retrieve import", "from voicedesk.policy.retrieve import"),
        ),
    ),
)

HEADER = (
    "# Copied from {repo} at {ref} ({commit}), {path}, by scripts/sync_sources.py. Do not edit here.\n"
    "# Only import lines are rewritten: src.<module> -> voicedesk.policy.<module>.\n"
)


def git(repo: Path, *args: str) -> bytes:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True).stdout


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def plan(source: Source, repo: Path) -> dict[str, bytes]:
    """Destination path -> bytes, read from the pinned commit."""
    out: dict[str, bytes] = {}
    listing = git(repo, "ls-tree", "-r", "--name-only", source.ref).decode().splitlines()
    for prefix, dest in source.trees:
        for path in listing:
            if path.startswith(prefix) and "__pycache__" not in path:
                out[dest + path[len(prefix) :]] = git(repo, "show", f"{source.ref}:{path}")
    commit = git(repo, "rev-parse", f"{source.ref}^{{commit}}").decode().strip()
    for path, dest in source.files:
        data = git(repo, "show", f"{source.ref}:{path}")
        if source.rewrites and dest.endswith(".py"):
            text = data.decode("utf-8")
            for old, new in source.rewrites:
                text = text.replace(old, new)
            header = HEADER.format(repo=source.repo, ref=source.ref, commit=commit[:7], path=path)
            data = (header + text).encode("utf-8")
        out[dest] = data
    return out


def sync(root: Path = ROOT, projects: Path = PROJECTS) -> dict[str, dict[str, Any]]:
    record: dict[str, dict[str, Any]] = {}
    for source in SOURCES:
        repo = projects / source.repo
        files = plan(source, repo)
        for rel, data in files.items():
            target = root / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        record[source.name] = {
            "repo": source.repo,
            "ref": source.ref,
            "commit": git(repo, "rev-parse", f"{source.ref}^{{commit}}").decode().strip(),
            "files": {rel: sha(data) for rel, data in sorted(files.items())},
        }
    sources_file = root / SOURCES_FILE.relative_to(ROOT)
    sources_file.parent.mkdir(parents=True, exist_ok=True)
    sources_file.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8", newline="\n")
    return record


def check(root: Path = ROOT) -> list[str]:
    sources_file = root / SOURCES_FILE.relative_to(ROOT)
    if not sources_file.exists():
        return ["src/voicedesk/SOURCES.json is missing: run scripts/sync_sources.py"]
    record = json.loads(sources_file.read_text(encoding="utf-8"))
    problems = []
    expected_dirs: dict[str, set[str]] = {}
    for name, entry in record.items():
        for rel, digest in entry["files"].items():
            target = root / rel
            if not target.is_file():
                problems.append(f"{name}: copied file missing: {rel}")
            elif sha(target.read_bytes()) != digest:
                problems.append(f"{name}: copied file changed: {rel}")
        for source in SOURCES:
            if source.name == name:
                for _, dest in source.trees:
                    expected_dirs.setdefault(dest, set()).update(r for r in entry["files"] if r.startswith(dest))
    # A file added inside a copied tree is a change to the copy too.
    for dest, known in expected_dirs.items():
        folder = root / dest
        if folder.is_dir():
            for path in folder.rglob("*"):
                rel = path.relative_to(root).as_posix()
                if path.is_file() and "__pycache__" not in rel and rel not in known:
                    problems.append(f"file added inside a copied folder: {rel}")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="compare the copies with SOURCES.json; change nothing")
    args = parser.parse_args(argv)
    if args.check:
        problems = check()
        for problem in problems:
            print(f"FAIL {problem}")
        if problems:
            return 1
        print("OK every copied file matches SOURCES.json")
        return 0
    record = sync()
    for name, entry in record.items():
        print(f"{name}: {len(entry['files'])} files at {entry['repo']}@{entry['ref']} ({entry['commit'][:7]})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
