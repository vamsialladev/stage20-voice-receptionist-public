"""Results Explorer figures: every figure matches its log row and its saved report. Synthetic data only."""

from __future__ import annotations

import dataclasses
import re

from explorer import figures as fx

GOOD = fx.Figure(
    id="t-m1",
    group="earlier",
    section="Sealed set",
    label="Answer accuracy (M1)",
    value="6/10",
    verdict="FAIL",
    mark=">= 90%",
    row=16,
    quote="M1 6/10 (missed)",
    report="sealed-001-extractive-2026-12-06",
    field="M1",
)


def test_every_figure_in_the_explorer_holds():
    assert fx.problems() == []


def test_a_good_figure_has_no_problems():
    assert fx.problems([GOOD]) == []


def test_a_wrong_value_is_caught():
    found = fx.problems([dataclasses.replace(GOOD, value="7/10")])
    assert any("report holds '6/10'" in p for p in found)


def test_a_quote_not_in_the_row_is_caught():
    found = fx.problems([dataclasses.replace(GOOD, quote="M1 9/10")])
    assert any("quote not in row" in p for p in found)


def test_a_verdict_against_the_report_is_caught():
    found = fx.problems([dataclasses.replace(GOOD, verdict="PASS")])
    assert any("report says FAIL" in p for p in found)


def test_a_pass_fail_figure_needs_its_mark():
    found = fx.problems([dataclasses.replace(GOOD, mark="")])
    assert any("pre-registered mark" in p for p in found)


def test_a_row_that_does_not_name_the_report_is_caught():
    found = fx.problems([dataclasses.replace(GOOD, row=15, quote="M1 6/10")])
    assert any("doesn't name" in p for p in found)


def test_missing_row_field_and_report_are_caught():
    assert any("no verification-log row" in p for p in fx.problems([dataclasses.replace(GOOD, row=9999)]))
    assert any("no field" in p for p in fx.problems([dataclasses.replace(GOOD, field="M99")]))
    assert any("no report" in p for p in fx.problems([dataclasses.replace(GOOD, report="nope")]))


def test_duplicate_ids_and_unknown_labels_are_caught():
    bad = dataclasses.replace(GOOD, group="other", verdict="MAYBE")
    found = fx.problems([GOOD, bad])
    assert any("duplicate id" in p for p in found)
    assert any("unknown group" in p for p in found)
    assert any("unknown verdict" in p for p in found)


def test_render_formats():
    assert fx.render({"k": 3, "n": 4}) == "3/4"
    assert fx.render({"count": 0, "pass": True}) == "0"
    assert fx.render([5, 26]) == "5/26"
    assert fx.render(8929.2, "ms") == "8,929 ms"
    assert fx.render(0.1241, "usd2") == "$0.12"
    assert fx.render(0.0167, "usd4") == "$0.0167"
    assert fx.render(0.311, "pct") == "31.1%"


def test_search_and_sections():
    figures = fx.load()
    assert fx.search(figures, "", []) == figures
    owner = fx.search(figures, "", ["owner"])
    assert owner and all(f.group == "owner" for f in owner)
    assert set(fx.sections(figures, "owner")) == {f.section for f in owner}


def test_no_owner_call_id_or_caller_wording_in_the_explorer():
    """The owner's set is public as its hash and aggregates only: no call ID reaches a figure."""
    text = fx.FIGURES.read_text(encoding="utf-8")
    owner_reports = {f.report for f in fx.load() if f.group == "owner"}
    for report in owner_reports:
        for call in fx.report_data(report)["calls"]:
            assert re.search(rf"\b{re.escape(str(call['id']))}\b", text) is None, call["id"]
