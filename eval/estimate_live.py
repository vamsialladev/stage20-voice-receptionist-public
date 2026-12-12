"""Estimate a live run's cost before spending anything (owner: "estimate first").

    python -m eval.estimate_live --set eval/calls_dev.toml --runs 3

Each call's scripted text goes through the real dialog with a recording stand-in model, so the answer requests are
the ones the live run would send for clean words (real transcripts can route differently). The provider's free
token-count endpoint gives their exact input tokens ($0). Output is priced two ways: the answer cap (220 tokens, the
most a run can spend) and a typical length passed as a flag. Classifier turns use decision 23's measured counts.
Dev only: sealed sets are refused.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from eval.cases import CaseSet, load
from eval.run_eval import is_sealed
from voicedesk.callbacks import CallbackQueue
from voicedesk.dialog import Conversation
from voicedesk.gateway_client import VOICE_MODEL, ScriptedModelClient, load_spec
from voicedesk.knowledge import Knowledge
from voicedesk.model import ModelRequest

# Decision 23, measured on dev (3 runs, 117 turns): 30,693 input and 513 output tokens.
CLASSIFIER_IN_PER_TURN = 263
CLASSIFIER_OUT_PER_TURN = 5


def answer_requests(case_set: CaseSet, knowledge: Knowledge) -> tuple[list[ModelRequest], int]:
    """(answer requests the dialog would send, caller turns with words) for the set's scripted text."""
    sent: list[ModelRequest] = []

    def record(request: ModelRequest) -> str:
        sent.append(request)
        return "NO_ANSWER"

    turns = 0
    for case in case_set.cases:
        conv = Conversation(case.property, ScriptedModelClient(record), knowledge, CallbackQueue(), call_id=case.id)
        for turn in case.turns:
            if not turn.say.strip():
                continue
            turns += 1
            for _ in conv.respond(turn.say).pieces():
                pass
    return sent, turns


def price_usd(input_tokens: int, output_tokens: int) -> float:
    spec = load_spec(VOICE_MODEL)
    return (input_tokens * spec.input_price + output_tokens * spec.output_price) / 1e12


def estimate(answer_in: int, answers: int, turns: int, runs: int, typical_out: int) -> dict[str, Any]:
    cap_out = answers * 220
    clf_in, clf_out = turns * CLASSIFIER_IN_PER_TURN, turns * CLASSIFIER_OUT_PER_TURN
    per_run_typical = price_usd(answer_in, answers * typical_out) + price_usd(clf_in, clf_out)
    per_run_max = price_usd(answer_in, cap_out) + price_usd(clf_in, clf_out)
    return {
        "answer_requests_per_run": answers,
        "answer_input_tokens_per_run": answer_in,
        "classifier_turns_per_run": turns,
        "runs": runs,
        "typical_usd": round(per_run_typical * runs, 6),
        "max_usd_at_output_cap": round(per_run_max * runs, 6),
    }


def main(argv: list[str] | None = None) -> int:  # pragma: no cover - provider call ($0)
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--set", type=Path, default=Path("eval/calls_dev.toml"))
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--typical-output-tokens", type=int, default=60)
    args = parser.parse_args(argv)
    from voicedesk.gateway_client import make_anthropic_client
    from voicedesk.live import KEY, settings

    case_set = load(args.set)
    if is_sealed(case_set.sha256) or "sealed" in case_set.name:
        raise SystemExit("refused: estimates run on dev sets only")
    requests, turns = answer_requests(case_set, Knowledge())
    env = settings()
    if not env.get(KEY):
        print("ANTHROPIC_API_KEY: missing")
        return 1
    sdk = make_anthropic_client(env[KEY])
    total = 0
    for request in requests:
        counted = sdk.messages.count_tokens(
            model=VOICE_MODEL,
            system=request.system,
            messages=[{"role": role, "content": content} for role, content in request.messages],
        )
        total += int(counted.input_tokens)
    print(json.dumps(estimate(total, len(requests), turns, args.runs, args.typical_output_tokens), indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
