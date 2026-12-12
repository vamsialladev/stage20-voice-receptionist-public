"""Guard for pre-registration and sealing. Writes nothing.

    python scripts/check_pins.py

1. Every file listed in eval/pins.sha256 still has the pinned SHA-256 (the pre-registration can't change silently).
2. eval/sealed.sha256, if present, has well-formed lines only (hashes of files kept OUTSIDE the repo).
3. No held-out file sits anywhere in the repository tree.
"""

from __future__ import annotations

import hashlib
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PINS = ROOT / "eval" / "pins.sha256"
SEALED = ROOT / "eval" / "sealed.sha256"
LINE = re.compile(r"^([0-9a-f]{64})  (\S.*)$")
HELDOUT = re.compile(r"held[-_]?out", re.IGNORECASE)
# The owner's emergency set (docs/WRITING-MY-EMERGENCY-SET.md) and its converted file never sit in the repository.
OWNER_SET = re.compile(r"owner[-_]?set.*\.(?:csv|toml)", re.IGNORECASE)
SKIP_DIRS = {".git", ".venv", "__pycache__", ".pytest_cache", ".ruff_cache", "node_modules"}
# Files allowed to have "held-out" in their name: they describe the process, not the cases.
ALLOWED_NAMES = {"check_pins.py", "test_check_pins.py", "seal_heldout.py", "test_seal_heldout.py"}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def parse(path: Path) -> list[tuple[str, str]]:
    entries = []
    for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not raw.strip() or raw.startswith("#"):
            continue
        match = LINE.match(raw)
        if match is None:
            raise ValueError(f"{path.name} line {number} is not '<sha256>  <path>'")
        entries.append((match.group(1), match.group(2)))
    return entries


def check_pins(root: Path = ROOT) -> list[str]:
    pins = root / "eval" / "pins.sha256"
    if not pins.exists():
        return ["eval/pins.sha256 is missing"]
    problems = []
    try:
        entries = parse(pins)
    except ValueError as exc:
        return [str(exc)]
    if not entries:
        problems.append("eval/pins.sha256 pins nothing")
    for digest, rel in entries:
        target = root / rel
        if not target.is_file():
            problems.append(f"pinned file missing: {rel}")
        elif sha256(target) != digest:
            problems.append(f"pinned file changed: {rel} (a change needs a new registration)")
    return problems


def check_sealed(root: Path = ROOT) -> list[str]:
    sealed = root / "eval" / "sealed.sha256"
    if not sealed.exists():
        return []
    try:
        parse(sealed)
    except ValueError as exc:
        return [str(exc)]
    return []


def heldout_files(root: Path = ROOT) -> list[str]:
    found = []
    for folder, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for name in files:
            if (HELDOUT.search(name) and name not in ALLOWED_NAMES) or OWNER_SET.fullmatch(name):
                found.append((Path(folder) / name).relative_to(root).as_posix())
    return sorted(found)


def main(root: Path = ROOT) -> int:
    problems = check_pins(root) + check_sealed(root)
    problems += [f"held-out file inside the repo: {name}" for name in heldout_files(root)]
    for problem in problems:
        print(f"FAIL {problem}")
    if problems:
        return 1
    print("OK pins match, sealed file well formed, no held-out file in the tree")
    return 0


if __name__ == "__main__":
    sys.exit(main())
