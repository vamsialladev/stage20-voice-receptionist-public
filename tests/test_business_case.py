from __future__ import annotations

from dataclasses import replace

import pytest

from scripts.business_case import SCENARIOS, Assumptions, main, project


def test_scenarios_are_ordered_and_base_matches_the_readme() -> None:
    nets = [project(SCENARIOS[k])["net_value_usd"] for k in ("pessimistic", "base", "optimistic")]
    assert nets == sorted(nets)
    assert round(nets[1]) == 11_233  # quoted in README "Business value (projection)"


def test_staff_time_is_saved_only_on_calls_staff_answer_today() -> None:
    nobody_answers = replace(Assumptions(), missed_share_today=1.0)
    r = project(nobody_answers)
    # No staff time is spent on those calls today, so the only change is review time for callbacks.
    assert r["front_desk_hours_saved_net"] < 0


def test_callbacks_cost_review_time() -> None:
    more = project(replace(Assumptions(), callback_rate=0.5))
    base = project(Assumptions())
    assert more["callback_review_cost_usd"] == pytest.approx(2 * base["callback_review_cost_usd"])


def test_cli_prints_a_table(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--scenarios"]) == 0
    assert "net_value_usd" in capsys.readouterr().out
    assert main(["--calls-per-night", "30"]) == 0
    assert "custom" in capsys.readouterr().out
