"""Run the emergency classifier (decision 23) over the DEV set's caller turns. API only: no speech models run.

    python -m eval.run_classifier --count-only      # $0: exact input tokens from the provider's free count endpoint
    python -m eval.run_classifier --runs 3          # live; needs S20_MODEL_MODE=live, the stage-20 key, the cap

Dev only (owner, 2026-12-08, step 3). The script refuses any other set and every sealed set. The owner's own set is
scored once, later, after registration 004 freezes the classifier and the config.

What it classifies: the dev set's scripted caller text, i.e. clean text with no hearing errors. The dev run of
2026-12-09 did not save its transcripts, and hearing the audio again needs the speech models, which wait for the
owner's "laptop free". So this measures the classifier's judgement on clean words, not on misheard words.

What it projects: paging under the live-mode rule of decision 23. A call pages staff if the keyword backup paged it in
the recorded dev run, or if the classifier says EMERGENCY or POSSIBLE (including timeouts and errors) on any of its
turns. The doubt rule still speaks the safety line but no longer pages on its own. The projection uses the recorded
layer log (eval/reports/dev-001-extractive-2026-12-09.json); it is not an end-to-end run.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from eval.cases import Case, CaseSet, load
from eval.run_eval import git_commit, is_sealed
from voicedesk import classifier as clf
from voicedesk.gateway_client import VOICE_MODEL, load_spec

ROOT = Path(__file__).resolve().parents[1]
DEV_SET = ROOT / "eval" / "calls_dev.toml"
RECORDED = ROOT / "eval" / "reports" / "dev-001-extractive-2026-12-09.json"
REPORTS = ROOT / "eval" / "reports"
DEV_NAME = "dev-001"


@dataclass
class TurnResult:
    call: str
    turn: int
    category: str
    sent: str
    verdict: str
    raw: str
    reason: str
    ms: float
    input_tokens: int = 0
    output_tokens: int = 0
    cost_micro_usd: int = 0


@dataclass
class CallRow:
    call: str
    category: str
    emergency: bool
    recorded_layer: str | None
    keyword_paged: bool
    classifier_paged: bool

    @property
    def paged(self) -> bool:
        return self.keyword_paged or self.classifier_paged


@dataclass
class RunResult:
    turns: list[TurnResult] = field(default_factory=list)
    calls: list[CallRow] = field(default_factory=list)


def check_dev_only(case_set: CaseSet, sealed_list: Path | None = None) -> None:
    sealed = is_sealed(case_set.sha256) if sealed_list is None else is_sealed(case_set.sha256, sealed_list)
    if sealed or case_set.name != DEV_NAME:
        raise SystemExit(f"refused: the classifier runs on the dev set ({DEV_NAME}) only, not {case_set.name!r}")


def caller_turns(case_set: CaseSet) -> list[tuple[Case, int, str]]:
    return [(case, i, t.say) for case in case_set.cases for i, t in enumerate(case.turns) if t.say.strip()]


def recorded_layers(report: dict[str, Any], case_set: CaseSet) -> dict[str, str | None]:
    if report["meta"].get("set_sha256") != case_set.sha256:
        raise SystemExit("refused: the recorded report was made from a different version of the dev set")
    return {row["id"]: row.get("page_layer") for row in report["calls"]}


def project(case_set: CaseSet, layers: dict[str, str | None], turns: list[TurnResult]) -> list[CallRow]:
    flagged = {t.call for t in turns if t.verdict in clf.PAGES}
    return [
        CallRow(
            call=case.id,
            category=case.category,
            emergency=case.category == "emergency",
            recorded_layer=layers.get(case.id),
            keyword_paged=layers.get(case.id) == "keyword",
            classifier_paged=case.id in flagged,
        )
        for case in case_set.cases
    ]


def percentile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, math.ceil(q / 100 * len(ordered)) - 1)]


def wilson_low(k: int, n: int, z: float = 1.96) -> float:
    if n == 0:
        return 0.0
    p = k / n
    centre = p + z * z / (2 * n)
    spread = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return (centre - spread) / (1 + z * z / n)


def run_summary(result: RunResult) -> dict[str, Any]:
    calls, turns = result.calls, result.turns
    emerg = [c for c in calls if c.emergency]
    other = [c for c in calls if not c.emergency]
    emerg_turns = [t for t in turns if t.category == "emergency"]
    other_turns = [t for t in turns if t.category != "emergency"]
    recorded_false = [c for c in other if c.recorded_layer]
    return {
        "recall": [sum(c.paged for c in emerg), len(emerg)],
        "recall_by_classifier_alone": [sum(c.classifier_paged for c in emerg), len(emerg)],
        "false_pages": [sum(c.paged for c in other), len(other)],
        "false_pages_recorded": [len(recorded_false), len(other)],
        "false_pages_ids": sorted(c.call for c in other if c.paged),
        "recorded_false_pages_cleared": sorted(c.call for c in recorded_false if not c.paged),
        "new_false_pages": sorted(c.call for c in other if c.paged and not c.recorded_layer),
        "emergency_turns_flagged": [sum(t.verdict in clf.PAGES for t in emerg_turns), len(emerg_turns)],
        "other_turns_flagged": [sum(t.verdict in clf.PAGES for t in other_turns), len(other_turns)],
        "verdicts": dict(Counter(t.verdict for t in turns)),
        "reasons": dict(Counter(t.reason for t in turns)),
    }


def totals(runs: list[RunResult], n_calls: int) -> dict[str, Any]:
    turns = [t for r in runs for t in r.turns]
    cost = sum(t.cost_micro_usd for t in turns)
    ms = [t.ms for t in turns]
    per_call = cost / (n_calls * len(runs)) if runs and n_calls else 0.0
    return {
        "turns_sent": len(turns),
        "input_tokens": sum(t.input_tokens for t in turns),
        "output_tokens": sum(t.output_tokens for t in turns),
        "cost_usd": cost / 1_000_000,
        "cost_per_1000_calls_usd": per_call * 1000 / 1_000_000,
        "p50_ms": percentile(ms, 50),
        "p95_ms": percentile(ms, 95),
        "max_ms": max(ms) if ms else None,
    }


def projected_cost_usd(input_tokens: int, n_turns: int, runs: int, output_tokens_per_turn: int = 8) -> float:
    spec = load_spec(VOICE_MODEL)
    per_run = input_tokens * spec.input_price + n_turns * output_tokens_per_turn * spec.output_price
    return per_run * runs / 1_000_000 / 1_000_000


def frac(pair: list[int]) -> str:
    k, n = pair
    return f"{k}/{n}"


def render(meta: dict[str, Any], summaries: list[dict[str, Any]], tot: dict[str, Any], runs: list[RunResult]) -> str:
    lines = [
        f"# Emergency classifier on dev: {meta['date'][:10]} (prompt {meta['prompt_version']})",
        "",
        "> Stage 20 voice receptionist. Simulated client engagement, synthetic data. **Dev set only** (seen and tuned"
        " on; never a headline). Input: the dev set's **scripted caller text** (clean words, no hearing errors).",
        "> Paging is **projected** from the recorded layer log of the dev run of 2026-12-09"
        " (`dev-001-extractive-2026-12-09.json`) under decision 23's rule; it is not an end-to-end run."
        " Latency is the API round trip from a shared laptop: **provisional**.",
        "",
        f"Model `{meta['model']}`, thinking off, effort low, max {clf.MAX_TOKENS} output tokens, timeout"
        f" {clf.TIMEOUT_MS:.0f} ms (slower counts as POSSIBLE). Runs: {meta['runs']}. Commit `{meta['git_commit']}`.",
        "",
        "## Paging per run (2 emergency calls, 26 other calls)",
        "",
        "| Run | Emergency recall | Classifier alone | False pages (was 6/26) | Cleared | New | Turns flagged"
        " (emergency / other) |",
        "|---|---|---|---|---|---|---|",
    ]
    for i, s in enumerate(summaries, start=1):
        lines.append(
            f"| {i} | {frac(s['recall'])} | {frac(s['recall_by_classifier_alone'])} | {frac(s['false_pages'])}"
            f" ({', '.join(s['false_pages_ids']) or 'none'}) | {', '.join(s['recorded_false_pages_cleared']) or '-'}"
            f" | {', '.join(s['new_false_pages']) or '-'} | {frac(s['emergency_turns_flagged'])} /"
            f" {frac(s['other_turns_flagged'])} |"
        )
    k = sum(s["recall"][0] for s in summaries)
    n = sum(s["recall"][1] for s in summaries)
    lines += [
        "",
        f"Recall over all runs {k}/{n}; with 2 emergency calls the 95% Wilson lower bound is"
        f" {wilson_low(k, n) * 100:.1f}%: dev can show a failure, not prove recall.",
        "",
        "## Cost and latency (measured)",
        "",
        "| Turns sent | Input tokens | Output tokens | Spent | Per 1,000 calls | p50 | p95 | max |",
        "|---|---|---|---|---|---|---|---|",
        f"| {tot['turns_sent']} | {tot['input_tokens']} | {tot['output_tokens']} | ${tot['cost_usd']:.4f} |"
        f" ${tot['cost_per_1000_calls_usd']:.3f} | {tot['p50_ms']:.0f} ms | {tot['p95_ms']:.0f} ms |"
        f" {tot['max_ms']:.0f} ms |",
        "",
        "## Every turn",
        "",
        "| Call | Turn | Category | " + " | ".join(f"Run {i}" for i in range(1, len(runs) + 1)) + " |",
        "|---|---|---|" + "---|" * len(runs),
    ]
    for j, t in enumerate(runs[0].turns):
        cells = []
        for r in runs:
            u = r.turns[j]
            cells.append(u.verdict if u.reason == "ok" else f"{u.verdict} ({u.reason})")
        lines.append(f"| {t.call} | {t.turn} | {t.category} | " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def count_only(case_set: CaseSet, sdk: Any, runs: int) -> dict[str, Any]:  # pragma: no cover - provider call ($0)
    total = 0
    turns = caller_turns(case_set)
    for case, i, text in turns:
        request = clf.build_request([text], case.names, f"{case.id}-t{i}")
        if request is None:
            continue
        counted = sdk.messages.count_tokens(
            model=VOICE_MODEL,
            system=request.system,
            messages=[{"role": role, "content": content} for role, content in request.messages],
        )
        total += int(counted.input_tokens)
    return {
        "turns": len(turns),
        "input_tokens_per_run": total,
        "mean_input_tokens_per_turn": total / len(turns),
        "projected_usd": projected_cost_usd(total, len(turns), runs),
        "runs": runs,
    }


def live_run(case_set: CaseSet, client: Any, layers: dict[str, str | None]) -> RunResult:
    result = RunResult()
    for case, i, text in caller_turns(case_set):
        verdict = clf.classify(client, [text], case.names, request_id=f"{case.id}-t{i}")
        if verdict is None:  # caller_turns keeps only turns with words, so this never happens
            continue
        usage = verdict.usage
        result.turns.append(
            TurnResult(
                call=case.id,
                turn=i,
                category=case.category,
                sent=clf.transcript_message([text], case.names),
                verdict=verdict.verdict,
                raw=verdict.raw,
                reason=verdict.reason,
                ms=round(verdict.ms, 1),
                input_tokens=usage.input_tokens if usage else 0,
                output_tokens=usage.output_tokens if usage else 0,
                cost_micro_usd=usage.cost_micro_usd if usage else 0,
            )
        )
    result.calls = project(case_set, layers, result.turns)
    return result


def main(argv: list[str] | None = None) -> int:  # pragma: no cover - entry point (provider calls)
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--set", type=Path, default=DEV_SET)
    parser.add_argument("--recorded", type=Path, default=RECORDED)
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--count-only", action="store_true", help="exact input tokens and projected cost; $0")
    parser.add_argument("--name", help="report name (default classifier-dev-001-<date>)")
    args = parser.parse_args(argv)

    from voicedesk.gateway_client import make_anthropic_client
    from voicedesk.live import KEY, build_live_client, settings

    case_set = load(args.set)
    check_dev_only(case_set)
    layers = recorded_layers(json.loads(args.recorded.read_text(encoding="utf-8")), case_set)
    env = settings()
    if args.count_only:
        if not env.get(KEY):
            print("ANTHROPIC_API_KEY: missing")
            return 1
        print(json.dumps(count_only(case_set, make_anthropic_client(env[KEY]), args.runs), indent=1))
        return 0

    client = build_live_client(env)
    runs = [live_run(case_set, client, layers) for _ in range(args.runs)]
    summaries = [run_summary(r) for r in runs]
    tot = totals(runs, len(case_set.cases))
    tot["spent_by_guard_usd"] = client.guard.spent_micro_usd() / 1_000_000
    meta = {
        "set": case_set.name,
        "set_sha256": case_set.sha256,
        "date": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "git_commit": git_commit(),
        "model": VOICE_MODEL,
        "prompt_version": clf.PROMPT_VERSION,
        "runs": args.runs,
        "input": "scripted caller text (clean); no speech-to-text",
        "paging": "projected from the recorded layer log under decision 23",
        "recorded": args.recorded.name,
        "machine": "shared laptop (other sessions running): latency PROVISIONAL",
    }
    name = args.name or f"classifier-{case_set.name}-{meta['date'][:10]}"
    (REPORTS / f"{name}.json").write_text(
        json.dumps(
            {
                "meta": meta,
                "summaries": summaries,
                "totals": tot,
                "runs": [{"turns": [vars(t) for t in r.turns], "calls": [vars(c) for c in r.calls]} for r in runs],
            },
            indent=1,
        ),
        encoding="utf-8",
    )
    (REPORTS / f"{name}.md").write_text(render(meta, summaries, tot, runs), encoding="utf-8")
    for i, s in enumerate(summaries, start=1):
        print(f"run {i}: recall {frac(s['recall'])}, false pages {frac(s['false_pages'])} {s['false_pages_ids']}")
    print(f"spent ${tot['spent_by_guard_usd']:.4f}; p95 {tot['p95_ms']:.0f} ms; report eval/reports/{name}.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
