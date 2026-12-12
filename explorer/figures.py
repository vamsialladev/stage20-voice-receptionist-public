"""Figures for the Stage 20 Results Explorer, and the checks that tie each one to its source.

Every figure in `explorer/figures.toml` names a numbered row of `docs/verification-log.md` and quotes it word for
word, and reads one stored value from a saved report in `eval/reports/` (or names a stored file). `problems()` lists
every figure whose quote, report, value, mark or verdict doesn't hold; the tests require an empty list. Standard
library only, so the checks run in CI without Streamlit. Simulated client engagement, synthetic data.
"""

from __future__ import annotations

import json
import re
import tomllib
from dataclasses import dataclass
from functools import cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIGURES = ROOT / "explorer" / "figures.toml"
LOG = ROOT / "docs" / "verification-log.md"
REPORTS = "eval/reports"
VERDICTS = {"PASS", "FAIL", "REPORTED", "PROVISIONAL"}
GROUPS = ("owner", "earlier", "classifier", "cost")
ROW = re.compile(r"^\| (\d+) \| (\d{4}-\d{2}-\d{2}) \|(.*)$", re.MULTILINE)
MARKUP = re.compile(r"\*\*|`")


@dataclass(frozen=True)
class Figure:
    id: str
    group: str
    section: str
    label: str
    value: str
    verdict: str
    row: int
    quote: str
    report: str = ""
    field: str = ""
    file: str = ""
    mark: str = ""
    note: str = ""
    fmt: str = ""


def load(path: Path = FIGURES) -> list[Figure]:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    return [Figure(**entry) for entry in data["figure"]]


@cache
def log_rows(path: Path = LOG) -> dict[int, tuple[str, str]]:
    """Row number -> (date, the whole row as written)."""
    text = path.read_text(encoding="utf-8")
    return {int(m.group(1)): (m.group(2), m.group(0)) for m in ROW.finditer(text)}


def log_row(row: int) -> str:
    return log_rows()[row][1]


def row_date(row: int) -> str:
    return log_rows().get(row, ("", ""))[0]


def plain(text: str) -> str:
    return MARKUP.sub("", text)


def report_data(report: str, root: Path = ROOT) -> dict:
    return json.loads((root / REPORTS / f"{report}.json").read_text(encoding="utf-8"))


def stored(figure: Figure, root: Path = ROOT):
    """The stored value a figure reads: a dotted path into the report's summary (or meta, with 'meta.')."""
    data = report_data(figure.report, root)
    parts = figure.field.split(".")
    node = data["meta"] if parts[0] == "meta" else data["summary"]
    for part in parts[1:] if parts[0] == "meta" else parts:
        node = node[int(part)] if isinstance(node, list) else node[part]
    return node


def render(value, fmt: str = "") -> str:
    """How a stored value must appear in the figure's value text."""
    if fmt == "ms":
        return f"{round(value):,} ms"
    if fmt == "usd2":
        return f"${value:.2f}"
    if fmt == "usd4":
        return f"${value:.4f}"
    if fmt == "pct":
        return f"{value:.1%}"
    if isinstance(value, dict) and {"k", "n"} <= value.keys():
        return f"{value['k']}/{value['n']}"
    if isinstance(value, dict) and "count" in value:
        return str(value["count"])
    if isinstance(value, list) and len(value) == 2:
        return f"{value[0]}/{value[1]}"
    return str(value)


def verdict_from(value) -> str | None:
    """PASS or FAIL as the report decided it, when it did."""
    if isinstance(value, dict) and isinstance(value.get("pass"), bool):
        return "PASS" if value["pass"] else "FAIL"
    return None


def problems(figures: list[Figure] | None = None, root: Path = ROOT) -> list[str]:
    figures = load() if figures is None else figures
    rows = log_rows()
    found: list[str] = []
    seen: set[str] = set()
    for f in figures:
        where = f"figure {f.id}"
        if f.id in seen:
            found.append(f"{where}: duplicate id")
        seen.add(f.id)
        if f.group not in GROUPS:
            found.append(f"{where}: unknown group {f.group}")
        if f.verdict not in VERDICTS:
            found.append(f"{where}: unknown verdict {f.verdict}")
        if f.row not in rows:
            found.append(f"{where}: no verification-log row {f.row}")
            continue
        row_text = plain(rows[f.row][1])
        if plain(f.quote) not in row_text:
            found.append(f"{where}: quote not in row {f.row}")
        if f.report:
            if not (root / REPORTS / f"{f.report}.json").is_file():
                found.append(f"{where}: no report {f.report}")
                continue
            if f.report not in row_text:
                found.append(f"{where}: row {f.row} doesn't name {f.report}")
            try:
                value = stored(f, root)
            except (KeyError, TypeError, IndexError, ValueError):
                found.append(f"{where}: no field {f.field} in {f.report}")
                continue
            if render(value, f.fmt) not in f.value:
                found.append(f"{where}: shows {f.value!r} but the report holds {render(value, f.fmt)!r}")
            decided = verdict_from(value)
            if decided and f.verdict in {"PASS", "FAIL"} and decided != f.verdict:
                found.append(f"{where}: verdict {f.verdict} but the report says {decided}")
            if decided and not f.mark:
                found.append(f"{where}: a pass/fail figure needs its pre-registered mark")
        elif f.file:
            if not (root / f.file).is_file():
                found.append(f"{where}: no file {f.file}")
            elif Path(f.file).name not in row_text and f.file not in row_text:
                found.append(f"{where}: row {f.row} doesn't name {f.file}")
        else:
            found.append(f"{where}: needs a report or a file")
    return found


def by_id(figures: list[Figure]) -> dict[str, Figure]:
    return {f.id: f for f in figures}


def sections(figures: list[Figure], group: str) -> dict[str, list[Figure]]:
    out: dict[str, list[Figure]] = {}
    for f in figures:
        if f.group == group:
            out.setdefault(f.section, []).append(f)
    return out


def source_path(figure: Figure) -> str:
    return f"{REPORTS}/{figure.report}.md" if figure.report else figure.file


def commit(figure: Figure, root: Path = ROOT) -> str:
    if not figure.report:
        return ""
    return str(report_data(figure.report, root)["meta"].get("git_commit", ""))


def search(figures: list[Figure], text: str, groups: list[str]) -> list[Figure]:
    needle = text.strip().lower()
    out = []
    for f in figures:
        if groups and f.group not in groups:
            continue
        hay = " ".join([f.id, f.label, f.value, f.section, f.report, f.file, f.note]).lower()
        if needle and needle not in hay:
            continue
        out.append(f)
    return out
