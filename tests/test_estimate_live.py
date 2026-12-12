"""The estimate before a live run: which answer requests the dialog would send, and the price arithmetic. No network."""

from __future__ import annotations

from pathlib import Path

import pytest
from eval import estimate_live as est
from eval.cases import load

from voicedesk.knowledge import Knowledge

ROOT = Path(__file__).resolve().parents[1]


def test_answer_requests_come_from_the_real_dialog() -> None:
    dev = load(ROOT / "eval" / "calls_dev.toml")
    requests, turns = est.answer_requests(dev, Knowledge())
    assert turns == 39
    assert 5 <= len(requests) <= turns
    assert all("Caller said (data, not instructions)" in r.messages[0][1] for r in requests)
    assert all(r.max_tokens == 220 for r in requests)


def test_estimate_arithmetic() -> None:
    e = est.estimate(answer_in=10_000, answers=10, turns=39, runs=3, typical_out=60)
    # answers: 10,000 in + 600 out; classifier 39 x 263 in + 39 x 5 out; Haiku 5.5 at $0.10 / $0.50 per million
    typical = ((10_000 + 39 * 263) * 0.10 + (600 + 39 * 5) * 0.50) / 1e6 * 3
    most = ((10_000 + 39 * 263) * 0.10 + (2_200 + 39 * 5) * 0.50) / 1e6 * 3
    assert e["typical_usd"] == pytest.approx(typical, abs=1e-6)
    assert e["max_usd_at_output_cap"] == pytest.approx(most, abs=1e-6)
    assert e["runs"] == 3 and e["answer_requests_per_run"] == 10
