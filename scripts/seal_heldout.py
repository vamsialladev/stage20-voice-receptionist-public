"""Seal the held-out call set: check it parses, then write its SHA-256 to eval/sealed.sha256.

    python scripts/seal_heldout.py ../stage20-voice-receptionist-sealed/calls_sealed.toml

The file itself stays outside the repository. Sealing again with a changed file adds a new line; the eval runner
only accepts a file whose hash is listed, and the report says which hash was scored.
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "src")]

from eval.cases import load  # noqa: E402

SEALED = ROOT / "eval" / "sealed.sha256"


def seal(path: Path, sealed: Path = SEALED, root: Path = ROOT) -> str:
    path = path.resolve()
    if root.resolve() in path.parents:
        raise SystemExit("refusing: the sealed set must live outside the repository")
    case_set = load(path)  # validates every case
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    try:
        shown = Path("..") / path.relative_to(root.resolve().parent)
    except ValueError:
        shown = Path(path.name)
    line = f"{digest}  {shown.as_posix()}\n"
    existing = sealed.read_text(encoding="utf-8") if sealed.exists() else ""
    if digest not in existing:
        sealed.write_text(existing + line, encoding="utf-8", newline="\n")
    print(f"sealed {case_set.name}: {len(case_set.cases)} calls, sha256 {digest}")
    return digest


if __name__ == "__main__":
    seal(Path(sys.argv[1]))
