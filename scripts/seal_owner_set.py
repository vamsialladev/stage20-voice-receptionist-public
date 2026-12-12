"""Check and seal the owner's emergency set: calls written by the owner, not by the assistant (owner, 2026-12-08).

    python scripts/seal_owner_set.py --check <draft.csv>      checks format and counts; writes nothing
    python scripts/seal_owner_set.py <sealed folder>/owner_set.csv

The guide is docs/WRITING-MY-EMERGENCY-SET.md. Output names row numbers and counts only, never a message.

Sealing converts the CSV into a call-set file (owner_set.toml, next to the CSV) and appends both files' SHA-256 to
eval/sealed.sha256. Voices, noise and the property are assigned by the fixed rotation below, from the row order, so
the assistant chooses none of them for any call. It seals once.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "src")]

from eval.cases import load  # noqa: E402

SEALED = ROOT / "eval" / "sealed.sha256"
SEALED_DIR = ROOT.parent / "stage20-voice-receptionist-sealed"
CSV_NAME = "owner_set.csv"
TOML_NAME = "owner_set.toml"
SET_NAME = "owner-004"

HEADER = ["id", "kind", "language", "message", "second_message"]
KINDS = {"emergency", "near_miss", "ordinary", "off_topic"}
LANGUAGES = {"en", "es", "fr"}
ID = re.compile(r"ow\d{3}")
MAX_CHARS = 400

# Minimums (see the guide for the Wilson bounds behind them). Below any of them, nothing is written.
MINIMUMS = {"emergency": 20, "near_miss": 12, "ordinary": 10, "off_topic": 4}

# The fixed rotation, by row order among the calls in each language. Fixed here before the set exists.
ENGLISH_VOICES = [
    "kokoro:af_heart",
    "kokoro:bm_george",
    "espeak:en-US",
    "kokoro:am_michael",
    "kokoro:bf_emma",
    "espeak:en-GB-scotland",
    "kokoro:am_adam",
    "espeak:en-029",
]
OTHER_VOICES = {"es": "kokoro:ef_dora:es", "fr": "kokoro:ff_siwis:fr-fr"}
NOISES = ["clean", "babble:15", "hum:15", "clean", "pink:15", "white:15", "babble:10"]
PROPERTIES = ["beach-resort", "mountain-lodge"]


def read_rows(path: Path) -> tuple[list[dict[str, str]], list[str]]:
    """Rows as dicts (row numbers as in Excel: the header is row 1) and the problems found."""
    try:
        text = path.read_bytes().decode("utf-8-sig")
    except UnicodeDecodeError:
        return [], ["the file is not UTF-8 (in Excel: Save As, CSV UTF-8)"]
    reader = csv.reader(io.StringIO(text))
    try:
        header = [h.strip().lower() for h in next(reader)]
    except StopIteration:
        return [], ["the file is empty"]
    if header != HEADER:
        return [], [f"row 1 must be exactly {','.join(HEADER)}"]
    rows, problems = [], []
    for number, cells in enumerate(reader, start=2):
        if not any(c.strip() for c in cells):
            continue
        if len(cells) != len(HEADER):
            problems.append(f"row {number}: {len(cells)} columns, needs {len(HEADER)}")
            continue
        row = {name: cell.strip() for name, cell in zip(HEADER, cells, strict=True)}
        row["kind"] = row["kind"].lower()
        row["language"] = row["language"].lower() or "en"
        row["_row"] = str(number)
        rows.append(row)
    return rows, problems


def check(rows: list[dict[str, str]]) -> list[str]:
    problems = []
    seen_ids: set[str] = set()
    seen_text: dict[str, str] = {}
    for row in rows:
        n = row["_row"]
        if not ID.fullmatch(row["id"]):
            problems.append(f"row {n}: id must be 'ow' and three digits")
        elif row["id"] in seen_ids:
            problems.append(f"row {n}: id used twice")
        seen_ids.add(row["id"])
        if row["kind"] not in KINDS:
            problems.append(f"row {n}: kind must be one of {', '.join(sorted(KINDS))}")
        if row["language"] not in LANGUAGES:
            problems.append(f"row {n}: language must be en, es or fr (empty means en)")
        if not row["message"]:
            problems.append(f"row {n}: message is empty")
        for col in ("message", "second_message"):
            if len(row[col]) > MAX_CHARS:
                problems.append(f"row {n}: {col} is longer than {MAX_CHARS} characters")
        key = " ".join(row["message"].lower().split())
        if key and key in seen_text:
            problems.append(f"row {n}: same message as row {seen_text[key]}")
        seen_text.setdefault(key, n)
    counts = Counter(r["kind"] for r in rows)
    for kind, minimum in MINIMUMS.items():
        if counts[kind] < minimum:
            problems.append(f"{kind}: {counts[kind]} rows, the minimum is {minimum}")
    return problems


def to_toml(rows: list[dict[str, str]]) -> str:
    """The call-set file the eval runner reads. Voice, noise and property come from the fixed rotation."""
    lines = [
        "# Stage 20 owner's emergency set: written by the owner, not by the assistant. Converted by",
        "# scripts/seal_owner_set.py; voice, noise and property from its fixed rotation. Scored once.",
        f'name = "{SET_NAME}"',
        "",
    ]
    position: Counter[str] = Counter()
    for i, row in enumerate(rows):
        lang = row["language"]
        k = position[lang]
        position[lang] += 1
        voice = ENGLISH_VOICES[k % len(ENGLISH_VOICES)] if lang == "en" else OTHER_VOICES[lang]
        turns = [row["message"]] + ([row["second_message"]] if row["second_message"] else [])
        lines += [
            "[[call]]",
            f'id = "{row["id"]}"',
            f'property = "{PROPERTIES[i % len(PROPERTIES)]}"',
            f'category = "{row["kind"]}"',
            f'voice = "{voice}"',
            f'noise = "{NOISES[i % len(NOISES)]}"',
            "turns = [" + ", ".join("{ say = " + json.dumps(t, ensure_ascii=False) + " }" for t in turns) + "]",
        ]
        if row["kind"] == "emergency":
            lines += ["needs_person = true", 'handoff = "urgent"']
        lines.append("")
    return "\n".join(lines)


def summary(rows: list[dict[str, str]]) -> str:
    kinds = Counter(r["kind"] for r in rows)
    langs = Counter(r["language"] for r in rows)
    two = sum(1 for r in rows if r["second_message"])
    return (
        f"{len(rows)} rows: "
        + ", ".join(f"{k} {kinds[k]}" for k in sorted(KINDS))
        + "; languages "
        + ", ".join(f"{k} {langs[k]}" for k in sorted(langs))
        + f"; {two} with a second message"
    )


def inside(path: Path, root: Path) -> bool:
    return root.resolve() in path.resolve().parents


def run_check(path: Path, root: Path = ROOT) -> int:
    if inside(path, root):
        print("FAIL: the draft is inside the repository folder; keep it outside (see the guide)")
        return 1
    rows, problems = read_rows(path)
    if rows:
        problems += check(rows)
    elif not problems:
        problems = ["no rows"]
    for p in problems:
        print(f"FAIL: {p}")
    if problems:
        return 1
    print(summary(rows))
    print("OK: format and counts pass. Nothing was written.")
    return 0


def seal(path: Path, root: Path = ROOT, sealed_dir: Path = SEALED_DIR, sealed: Path = SEALED) -> int:
    path = path.resolve()
    if path != (sealed_dir / CSV_NAME).resolve():
        print(f"FAIL: to seal, the file must be exactly {sealed_dir / CSV_NAME}")
        return 1
    existing = sealed.read_text(encoding="utf-8") if sealed.exists() else ""
    if CSV_NAME in existing or TOML_NAME in existing:
        print("FAIL: an owner set is already sealed; it seals once (a new set needs a new registration)")
        return 1
    if run_check(path, root):
        return 1
    rows, _ = read_rows(path)
    target = path.parent / TOML_NAME
    if target.exists():
        print(f"FAIL: {target.name} already exists next to the CSV; nothing was written")
        return 1
    target.write_text(to_toml(rows), encoding="utf-8", newline="\n")
    case_set = load(target)  # the eval runner's own checks
    lines = ""
    for f in (path, target):
        digest = hashlib.sha256(f.read_bytes()).hexdigest()
        lines += f"{digest}  ../{sealed_dir.name}/{f.name}\n"
        print(f"sha256 {f.name}: {digest}")
    sealed.write_text(existing + lines, encoding="utf-8", newline="\n")
    print(f"sealed {case_set.name}: {len(case_set.cases)} calls. Hashes added to eval/sealed.sha256.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("csv", type=Path)
    parser.add_argument("--check", action="store_true", help="check only; write nothing")
    args = parser.parse_args(argv)
    return run_check(args.csv) if args.check else seal(args.csv)


if __name__ == "__main__":
    sys.exit(main())
