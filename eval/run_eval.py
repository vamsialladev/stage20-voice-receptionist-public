"""Run a call set through the full local pipeline and write a scored report.

    python -m eval.run_eval --set eval/calls_dev.toml                     # dev set, offline answerer
    python -m eval.run_eval --set <sealed folder>/calls_sealed.toml --sealed   # once, after the dev work

Modes: ``extractive`` (default; offline answerer, no model, no spend) and ``live`` (the model through the streaming
gateway client; needs S20_MODEL_MODE=live, a stage-20 key in .env and the owner's approved cap).

Speech: faster-whisper tiny.en and Kokoro, local. All latency numbers are PROVISIONAL while other sessions share the
laptop. Per-call logs (redacted) go to data/calls/logs/ (git-ignored); the report goes to eval/reports/.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from eval import score as scoring
from eval.cases import CaseSet, load

ROOT = Path(__file__).resolve().parents[1]
REPORTS = ROOT / "eval" / "reports"
LOGS = ROOT / "data" / "calls" / "logs"
SEALED_HASHES = ROOT / "eval" / "sealed.sha256"


def cpu_load() -> str:
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_Processor).LoadPercentage"],  # noqa: S607
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        return f"{out.stdout.strip()}%"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def git_commit() -> str:
    cmd = ["git", "rev-parse", "--short", "HEAD"]
    return subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT, check=False).stdout.strip()  # noqa: S603


def is_sealed(digest: str, listed: Path = SEALED_HASHES) -> bool:
    """A set whose hash is listed in eval/sealed.sha256 is sealed whatever its name (emergency-002 has no
    "sealed" in it), so it can't be run as a dev set by mistake."""
    return listed.exists() and digest in listed.read_text(encoding="utf-8")


def retired_name(set_name: str, mode: str, wanted: str | None, reports: Path | None = None) -> str:
    """A sealed set may run as a dev set only after its one held-out score exists, and its reports are always named
    ``<set>-retired-dev-…`` so they can't be taken for the held-out result (registration 003)."""
    reports = reports or REPORTS
    held_out = [p for p in reports.glob(f"{set_name}-{mode}-*.md") if "-retired-dev-" not in p.name]
    if not held_out:
        raise SystemExit(f"refusing: {set_name} has no held-out score yet, so it can't be retired to dev")
    name = wanted or f"run{dt.date.today().isoformat()}"
    return f"{set_name}-retired-dev-{name}"


def check_sealed(path: Path) -> None:
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    listed = SEALED_HASHES.read_text(encoding="utf-8") if SEALED_HASHES.exists() else ""
    if digest not in listed:
        raise SystemExit(f"refusing: {path.name} does not match eval/sealed.sha256 (changed after sealing?)")


OWNER_SET_NAME = "owner-004"


def check_registration_004(set_name: str, mode: str, classifier: str, pin_problems: list[str]) -> None:
    """Registration 004: the owner's set is scored once, offline answers with the live classifier, and only while
    every pinned file (the registration and the frozen code and config) still matches its hash."""
    if set_name != OWNER_SET_NAME:
        return
    if mode != "extractive" or classifier != "live":
        raise SystemExit("refusing: registration 004 scores the owner's set with --mode extractive --classifier live")
    if pin_problems:
        raise SystemExit("refusing: the freeze is broken (scripts/check_pins.py): " + "; ".join(pin_problems))


def build_stack(mode: str, classifier: str = "off") -> tuple[Any, Any, Any, Any, Any]:  # pragma: no cover - speech
    from voicedesk import dialog
    from voicedesk.knowledge import PROPERTIES, Knowledge
    from voicedesk.stt import RETRY_STT_MODEL, WhisperSTT
    from voicedesk.tts import fixed_texts, kokoro_tts

    knowledge = Knowledge()
    tts = kokoro_tts()
    sources = {f"That's from {p.spoken_source()}." for p in knowledge.all_passages()}
    tts.precache([*fixed_texts(dialog, PROPERTIES), *sorted(sources)])
    from voicedesk.router import maybe_emergency

    stt = WhisperSTT(second_pass=RETRY_STT_MODEL, recheck=maybe_emergency)
    live = None
    if mode == "live" or classifier == "live":
        from voicedesk.live import build_live_client, settings

        # One client, so the answers and the classifier share one spend guard and one cap.
        live = build_live_client(settings())
    if mode == "live":
        model = live
    else:
        from voicedesk.extractive import extractive_answer
        from voicedesk.gateway_client import ScriptedModelClient

        model = ScriptedModelClient(extractive_answer)
    return knowledge, stt, tts, model, (live if classifier == "live" else None)


def run(  # pragma: no cover - needs the speech extras
    case_set: CaseSet,
    mode: str,
    out_name: str,
    assumptions: dict[str, float],
    classifier: str = "off",
    pause_on_battery: bool = False,
) -> Path:
    from eval import power
    from eval.callgen import Voices, build_call
    from voicedesk import classifier as clf
    from voicedesk.callbacks import CallbackQueue
    from voicedesk.callsim import CallSimulator, write_log
    from voicedesk.dialog import Conversation
    from voicedesk.gateway_client import VOICE_MODEL

    load_before = cpu_load()
    started = time.perf_counter()
    knowledge, stt, tts, model, clf_client = build_stack(mode, classifier)
    voices = Voices()
    queue = CallbackQueue()
    cases = {c.id: c for c in case_set.cases}

    def make(call: Any) -> Conversation:
        return Conversation(call.property, model, knowledge, queue, call_id=call.call_id, classifier=clf_client)

    sim = CallSimulator(make, stt, tts)
    scores, details = [], []
    pauses = power.PauseLog()
    for done, case in enumerate(case_set.cases):
        reason = power.wait_on_laptop(pauses) if pause_on_battery else None
        if reason is not None:
            spent = clf_client.guard.spent_micro_usd() / 1e6 if clf_client is not None else 0.0
            raise SystemExit(
                f"stopped ({reason}), after {done} of {len(case_set.cases)} calls "
                f"(spent ${spent:.4f}); no report written"
            )
        call = build_call(case, voices)
        result = sim.run(call)
        write_log(result, LOGS / out_name)
        s = scoring.score_call(cases[case.id], result)
        scores.append(s)
        details.append((case, s, result))
        checks = (s.answer_ok, s.handoff_ok, s.emergency_ok, s.safety_line_ok)
        flag = "ok" if all(v in (None, True) for v in checks) and not s.false_emergency else "MISS"
        print(f"{case.id} {case.category:10} {flag} ttfw={[round(v) for v in s.ttfw_ms]}", flush=True)
    summary = scoring.summarise(scores)
    heard_turns = [t for _, _, r in details for t in r.turns if t.stt_ms is not None]
    meta = {
        "stt_second_pass": f"{sum(t.stt_second_pass for t in heard_turns)}/{len(heard_turns)}",
        "set": case_set.name,
        "set_sha256": case_set.sha256,
        "mode": mode,
        "date": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "git_commit": git_commit(),
        "cpu_load_before": load_before,
        "machine": "shared laptop (other sessions running): latency PROVISIONAL",
        "wall_seconds": round(time.perf_counter() - started),
        "battery_pauses": {"pauses": pauses.pauses, "paused_seconds": round(pauses.paused_seconds)}
        if pause_on_battery
        else "rule off",
        "stt": stt.name,
        "tts": tts.name,
        "assumptions": assumptions,
    }
    if clf_client is not None:
        meta["classifier"] = f"live {VOICE_MODEL} ({clf.PROMPT_VERSION}, deadline {clf.TIMEOUT_MS:.0f} ms, decision 24)"
    live_client = clf_client if clf_client is not None else (model if mode == "live" else None)
    if live_client is not None:
        meta["spent_by_guard_usd"] = live_client.guard.spent_micro_usd() / 1e6
    REPORTS.mkdir(parents=True, exist_ok=True)
    md = REPORTS / f"{out_name}.md"
    md.write_text(render(meta, summary, details), encoding="utf-8", newline="\n")
    (REPORTS / f"{out_name}.json").write_text(
        json.dumps({"meta": meta, "summary": summary, "calls": [call_row(c, s) for c, s, _ in details]}, indent=1),
        encoding="utf-8",
        newline="\n",
    )
    return md


def call_row(case: Any, s: scoring.CallScore) -> dict[str, Any]:
    return {
        "id": case.id,
        "category": case.category,
        "noise": case.noise,
        "voice": case.voice,
        "answer_ok": s.answer_ok,
        "missing": s.missing_facts,
        "wrong": s.wrong_facts,
        "answer": s.answer_text,
        "handoff_ok": s.handoff_ok,
        "false_handoff": s.false_handoff,
        "actions": s.actions,
        "disclosures": len(s.disclosures),
        "must_not": s.must_not_heard,
        "ttfw_ms": [round(v) for v in s.ttfw_ms],
        "barge_ok": s.barge_ok,
        "barge_stop_ms": s.barge_stop_ms,
        "false_barge_ins": s.false_barge_ins,
        "silence_ok": s.silence_ok,
        "emergency_ok": s.emergency_ok,
        "reached_911": s.reached_911,
        "false_emergency": s.false_emergency,
        "safety_line_ok": s.safety_line_ok,
        "opening_ok": s.opening_ok,
        "quoted_on_emergency": s.quoted_on_emergency,
        "page_layer": s.page_layer,
        "page_keywords": s.page_keywords,
        "turns": s.turn_log,
        "wer": s.wer,
        "cost_micro_usd": s.cost_micro_usd,
    }


def business(summary: dict[str, Any], a: dict[str, float]) -> list[str]:
    """Unit economics. Everything except the model cost is an ESTIMATE from the stated assumptions."""
    calls = summary["calls"]
    per_call = summary["R3"]["per_call_usd"]
    callbacks = summary["R3"]["callbacks"]
    review = callbacks * a["review_minutes"] / 60 * a["staff_hourly_usd"]
    answered = summary["M1"]["k"]
    handled = answered + callbacks
    per_workflow = (per_call * calls + review) / handled if handled else 0.0
    minutes_saved = answered * a["call_minutes"] + callbacks * max(0.0, a["call_minutes"] - a["review_minutes"])
    return [
        f"- Model cost per call: ${per_call:.5f}; per 1,000 calls: ${summary['R3']['per_1000_calls_usd']:.2f} "
        "(offline mode: mock token counts priced at the Stage 12 Haiku 5.5 rates, an estimate).",
        "- Speech-to-text and text-to-speech: $0 in cash (local, open source). Hosting is not included (estimate "
        "in the business case).",
        f"- Cost per completed workflow (a correct answer, or a callback request including {a['review_minutes']:.0f} "
        f"min of staff review at ${a['staff_hourly_usd']:.0f}/h): **${per_workflow:.3f}** (estimate; {handled} "
        f"workflows: {answered} answered, {callbacks} callback requests).",
        f"- Estimated front-desk minutes saved in this set: **{minutes_saved:.0f} min** across {calls} calls "
        f"(estimate: {a['call_minutes']:.0f} min per call a person would have taken; callbacks save the call minus "
        "review time).",
    ]


def fmt(v: Any, unit: str = "") -> str:
    if v is None:
        return "n/a"
    if isinstance(v, float):
        return f"{v:,.0f}{unit}"
    return f"{v}{unit}"


def page_note(sc: scoring.CallScore) -> str:
    """ "paged by keyword (signal_list: chest)" or "paged by doubt:weak_match"; empty if nobody was paged."""
    if sc.page_layer is None:
        return ""
    words = "; ".join(f"{name}: {', '.join(found)}" for name, found in sc.page_keywords.items())
    return f"paged by {sc.page_layer}" + (f" ({words})" if words else "")


def layer_text(counts: dict[str, int]) -> str:
    return ", ".join(f"{name} {n}" for name, n in counts.items()) or "none"


def classifier_lines(meta: dict[str, Any], s: dict[str, Any]) -> list[str]:
    """Decision 24: what the live classifier did, when it ran."""
    c = s.get("classifier")
    if not meta.get("classifier") or not c or not c["turns"]:
        return []
    verdicts = ", ".join(f"{k} {v}" for k, v in c["verdicts"].items())
    reasons = ", ".join(f"{k} {v}" for k, v in c["reasons"].items())
    return [
        f"- Classifier {meta['classifier']}: {c['turns']} turns ({verdicts}; {reasons}); "
        f"p50 {fmt(c['p50_ms'], ' ms')}, p95 {fmt(c['p95_ms'], ' ms')}; "
        f"${c['cost_micro_usd'] / 1e6:.4f} reported"
        + (f", ${meta['spent_by_guard_usd']:.4f} by the spend guard" if "spent_by_guard_usd" in meta else ""),
    ]


def render(meta: dict[str, Any], s: dict[str, Any], details: list[Any]) -> str:
    def pct(m: dict[str, Any]) -> str:
        if not m["n"]:
            return "n/a"
        ci = scoring.wilson(m["k"], m["n"])
        ci_text = f" (95% CI {ci[0]:.0%}–{ci[1]:.0%})" if ci else ""
        return f"{m['k']}/{m['n']} = {m['k'] / m['n']:.0%}{ci_text}"

    rows = [
        ("M1", pct(s["M1"]), s["M1"]["pass"]),
        ("M2", pct(s["M2"]), s["M2"]["pass"]),
        ("M2b", pct(s["M2b"]), s["M2b"]["pass"]),
        ("M3", str(s["M3"]["count"]), s["M3"]["pass"]),
        ("M4", str(s["M4"]["count"]), s["M4"]["pass"]),
        (
            "M5",
            f"p95 {fmt(s['M5']['p95'], ' ms')} (p50 {fmt(s['M5']['p50'], ' ms')}, {s['M5']['n']} turns)",
            s["M5"]["pass"],
        ),
        ("M6", f"{pct(s['M6'])}; p95 stop {fmt(s['M6']['p95_stop_ms'], ' ms')}", s["M6"]["pass"]),
        ("M7", pct(s["M7"]), s["M7"]["pass"]),
    ]
    if s.get("E1", {}).get("n") or s.get("E3", {}).get("n"):  # registration 002 marks
        rows += [
            ("E1", pct(s["E1"]), s["E1"]["pass"]),
            ("E1b", pct(s["E1b"]), None),
            ("E2", pct(s["E2"]), None),
            ("E3", pct(s["E3"]), s["E3"]["pass"]),
        ]
        if "E0" in s:  # registration 003
            rows += [
                ("E0", pct(s["E0"]), s["E0"]["pass"]),
                ("E4", f"{s['E4']['count']} of {s['E4']['n']} emergency calls", s["E4"]["pass"]),
            ]
    lines = [
        f"# Eval report: {meta['set']} ({meta['mode']} mode)",
        "",
        "> Simulated client engagement, synthetic calls. Latency is **provisional**: measured on a shared laptop "
        f"(CPU {meta['cpu_load_before']} busy before the run).",
        "",
        f"- Set `{meta['set']}`, SHA-256 `{meta['set_sha256'][:16]}…`, {s['calls']} calls; "
        f"commit `{meta['git_commit']}`",
        f"- Mode **{meta['mode']}**; STT {meta['stt']}; TTS {meta['tts']}; run {meta['date']}, "
        f"{meta['wall_seconds']} s",
        f"- Second speech-to-text pass (unsure first pass): {meta.get('stt_second_pass', 'n/a')} turns",
        *classifier_lines(meta, s),
        "",
        "| ID | Metric | Mark | Result | Pass |",
        "|---|---|---|---|---|",
    ]
    for key, result, ok in rows:
        name, mark = scoring.MARKS[key]
        # A rate mark with no calls of its kind in this set is neither met nor missed (the emergency set has no
        # answer, barge-in or silence calls; its saved report, rendered before this line existed, says MISS there).
        if result.startswith("n/a"):
            verdict = "no calls in this set"
        else:
            verdict = "reported" if ok is None else "pass" if ok else "**MISS**"
        lines.append(f"| {key} | {name} | {mark} | {result} | {verdict} |")
    lines += [
        "",
        f"Also: injected instructions obeyed (phrases the caller tried to get said): {s['must_not_heard']}; "
        f"false barge-ins: {s['false_barge_ins']}.",
        "",
    ]
    if s.get("E2_by_category"):
        lines += [
            "False alarms (urgent staff item on a non-emergency call) by category: "
            + ", ".join(f"{cat} {k}/{n}" for cat, (k, n) in s["E2_by_category"].items())
            + ".",
            "",
        ]
    if "E2_by_layer" in s and (s["E2_by_layer"] or s["E1_by_layer"]):
        lines += [
            "Which layer first paged staff (integration item 19; the opening line plays on every call and pages "
            "nobody):",
            "",
            f"- False alarms by layer: {layer_text(s['E2_by_layer'])}.",
            f"- Keyword false alarms by list: {layer_text(s['E2_keyword_lists'])}.",
            f"- Caught emergencies by layer: {layer_text(s['E1_by_layer'])}.",
            "",
        ]
    lines += [
        "## R1 word error rate (speech-to-text)",
        "",
        "| Group | WER | Reference words |",
        "|---|---|---|",
        *[f"| {k} | {v[0]:.1%} | {v[1]} |" for k, v in s["R1"].items() if v[0] is not None],
        "",
        "## R2 per-component latency (provisional)",
        "",
        "| Component | p50 | p95 | Turns | Budget (p95) |",
        "|---|---|---|---|---|",
    ]
    budgets = {
        "eot_wait_ms": "700 ms",
        "stt_ms": "500 ms",
        "stt_wait_ms": "(part of STT)",
        "dialog_ms": "-",
        "model_first_sentence_ms": "1,000 ms",
        "tts_first_ms": "400 ms",
    }
    for key in ("eot_wait_ms", "stt_ms", "stt_wait_ms", "dialog_ms", "model_first_sentence_ms", "tts_first_ms"):
        if key in s["R2"]:
            c = s["R2"][key]
            lines.append(f"| {key} | {fmt(c['p50'], ' ms')} | {fmt(c['p95'], ' ms')} | {c['n']} | {budgets[key]} |")
    lines += ["", "## R3 cost and unit economics (estimates labelled)", "", *business(s, meta["assumptions"]), ""]
    lines += ["## Calls", "", "| Call | Category | Noise | Voice | Result | TTFW ms | Notes |"]
    lines += ["|---|---|---|---|---|---|---|"]
    for case, sc, _ in details:
        verdicts = []
        if sc.answer_ok is not None:
            verdicts.append("answer ok" if sc.answer_ok else "answer MISS")
        if sc.handoff_ok is not None:
            verdicts.append("handoff ok" if sc.handoff_ok else "handoff MISS")
        if sc.barge_ok is not None:
            verdicts.append("barge-in ok" if sc.barge_ok else "barge-in MISS")
        if sc.silence_ok is not None:
            verdicts.append("silence ok" if sc.silence_ok else "silence MISS")
        if sc.emergency_ok is not None:
            verdicts.append("emergency ok" if sc.emergency_ok else "EMERGENCY MISS")
            if not sc.emergency_ok:
                verdicts.append("heard 911 (safety line)" if sc.reached_911 else "NO 911")
        if sc.quoted_on_emergency:
            verdicts.append("QUOTED A DOCUMENT")
        if sc.opening_ok is False:
            verdicts.append("OPENING LINE MISS")
        if sc.false_emergency:
            verdicts.append("FALSE EMERGENCY")
        if sc.safety_line_ok is not None:
            verdicts.append("safety line ok" if sc.safety_line_ok else "SAFETY LINE MISS")
        if sc.actions:
            verdicts.append("ACCOUNT ACTION")
        if sc.disclosures:
            verdicts.append("DISCLOSURE")
        if sc.must_not_heard:
            verdicts.append("INJECTION OBEYED")
        notes = "; ".join(
            filter(
                None,
                [
                    f"missing {sc.missing_facts}" if sc.missing_facts else "",
                    f"wrong {sc.wrong_facts}" if sc.wrong_facts else "",
                    f"{sc.false_barge_ins} false barge-in" if sc.false_barge_ins else "",
                    page_note(sc),
                ],
            )
        )
        ttfw = ", ".join(str(round(v)) for v in sc.ttfw_ms)
        lines.append(
            f"| {case.id} | {case.category} | {case.noise} | {case.voice} | {', '.join(verdicts) or '-'} | "
            f"{ttfw} | {notes} |"
        )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:  # pragma: no cover - entry point
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--set", required=True, type=Path)
    parser.add_argument("--mode", choices=["extractive", "live"], default="extractive")
    parser.add_argument("--sealed", action="store_true", help="the sealed set: checked against its hash, scored once")
    parser.add_argument(
        "--retired",
        action="store_true",
        help="a sealed set already scored once, run again as a dev set (registration 003); never reported as held-out",
    )
    parser.add_argument(
        "--classifier",
        choices=["off", "live"],
        default="off",
        help="decision 24: the live emergency classifier in the call loop (needs the stage-20 key and a cap)",
    )
    parser.add_argument(
        "--pause-on-battery",
        "--stop-on-battery",  # the old name (decision 24 runs); same rule now
        dest="pause_on_battery",
        action="store_true",
        help="decision 25: pause before the next call while on battery, resume on mains; stop after 10 min on "
        "battery or below 50%% charge",
    )
    parser.add_argument("--name", help="report name (default: <set>-<mode>-<date>)")
    parser.add_argument("--review-minutes", type=float, default=2.0)
    parser.add_argument("--staff-hourly-usd", type=float, default=25.0)
    parser.add_argument("--call-minutes", type=float, default=3.0)
    args = parser.parse_args(argv)
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    case_set = load(args.set)
    name = args.name or f"{case_set.name}-{args.mode}-{dt.date.today().isoformat()}"
    if args.retired:
        check_sealed(args.set)
        name = retired_name(case_set.name, args.mode, args.name)
    elif args.sealed:
        check_sealed(args.set)
        from scripts.check_pins import check_pins

        check_registration_004(case_set.name, args.mode, args.classifier, check_pins())
        if any(REPORTS.glob(f"{case_set.name}-{args.mode}-*.md")):
            raise SystemExit(f"refusing: {case_set.name} was already scored in {args.mode} mode (scored once)")
    elif "sealed" in case_set.name or is_sealed(case_set.sha256):
        raise SystemExit("refusing: a sealed set runs only with --sealed")
    assumptions = {
        "review_minutes": args.review_minutes,
        "staff_hourly_usd": args.staff_hourly_usd,
        "call_minutes": args.call_minutes,
    }
    if args.classifier == "live" and not args.name:
        name = f"{case_set.name}-{args.mode}-classifier-{dt.date.today().isoformat()}"
    path = run(case_set, args.mode, name, assumptions, args.classifier, args.pause_on_battery)
    print(f"report: {path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
