"""Decision 24: the live classifier in the call loop. A real 1.5 s deadline (late = POSSIBLE = page), quoted answers
held until the verdict, fixed replies at once, and the doubt rules paging only through the classifier.
``scripts/planted_bugs.py`` breaks each part on purpose and requires these tests to fail. No network: scripted
clients stand in for the model."""

from __future__ import annotations

import time
from collections.abc import Iterator

import numpy as np
import pytest
from eval import score as sc
from eval.cases import parse_case
from eval.run_eval import classifier_lines

from voicedesk import classifier as clf
from voicedesk import dialog
from voicedesk.callbacks import CallbackQueue
from voicedesk.callsim import CallerTurn, CallScript, CallSimulator
from voicedesk.dialog import DOUBT_NO_PAGE, FAIL_SAFE, FAIL_SAFE_AGAIN, FIXED, SAFETY_LINE, Conversation
from voicedesk.gateway_client import ScriptedModelClient
from voicedesk.knowledge import Knowledge
from voicedesk.model import Delta, ModelRequest, ModelUnavailable, ModelUsage
from voicedesk.router import Kind, is_emergency
from voicedesk.stt import ScriptedSTT
from voicedesk.tts import ScriptedTTS, fixed_texts

KNOWLEDGE = Knowledge()
ANSWER = "Check-out is at 11:00 AM [1]."
EMERGENCY_REPLY = FIXED[Kind.EMERGENCY]
SR = 16_000


def verdicts(reply: str, ms: float = 300.0) -> ScriptedModelClient:
    """A classifier that always says ``reply``, ``ms`` of simulated time after the request."""
    return ScriptedModelClient(lambda _req: reply, first_token_ms=ms)


def conv(classifier=None, timeout_ms: float = clf.TIMEOUT_MS) -> Conversation:
    return Conversation(
        "beach-resort",
        ScriptedModelClient(lambda _req: ANSWER),
        KNOWLEDGE,
        CallbackQueue(),
        classifier=classifier,
        classifier_timeout_ms=timeout_ms,
    )


def pieces(turn: dialog.Turn) -> list[dialog.Spoken]:
    return list(turn.pieces())


def said(turn: dialog.Turn) -> str:
    return " ".join(p.text for p in pieces(turn))


def pages(c: Conversation) -> int:
    return c.handoffs.count("urgent_page")


class Slow:
    """A classifier whose request takes ``seconds`` of real time before it starts."""

    name, streaming = "slow", True

    def __init__(self, seconds: float) -> None:
        self.seconds = seconds

    def stream(self, request: ModelRequest):
        time.sleep(self.seconds)
        return verdicts("NO", 1.0).stream(request)


class _Dribble:
    def __init__(self, seconds: float) -> None:
        self.seconds, self.cancelled = seconds, False

    def __iter__(self) -> Iterator[Delta]:
        time.sleep(self.seconds)
        yield Delta("NO", 1.0)

    def cancel(self) -> None:
        self.cancelled = True

    @property
    def usage(self) -> ModelUsage:
        return ModelUsage("m", "p")


class SlowStream:
    """A classifier that opens at once but whose reply arrives late."""

    name, streaming = "slow-stream", True

    def __init__(self, seconds: float) -> None:
        self.opened = _Dribble(seconds)

    def stream(self, request: ModelRequest) -> _Dribble:
        return self.opened


class Down:
    name, streaming = "down", True

    def stream(self, request: ModelRequest):
        raise ModelUnavailable("overloaded")


# --- verdict NO: the call goes on --------------------------------------------------------------------------------


def test_no_quotes_the_answer_only_after_the_verdict() -> None:
    c = conv(verdicts("NO", 600))
    turn = c.respond("What time is check-out?")
    out = pieces(turn)
    assert turn.verdict is not None and turn.verdict.verdict == "NO" and turn.verdict.ms == pytest.approx(600)
    model = [p for p in out if p.source == "model"]
    assert model and model[0].text.startswith("Check-out is at 11") and model[0].at_ms >= 600
    assert pages(c) == 0 and turn.layer is None and not turn.paged


def test_fixed_replies_do_not_wait_for_the_verdict() -> None:
    c = conv(verdicts("NO", 900))
    turn = c.respond("Can I speak to a real person, please?")
    out = pieces(turn)
    assert out[0].at_ms == 0.0 and out[0].text == FIXED[Kind.HUMAN]
    assert turn.verdict is not None and turn.verdict.verdict == "NO"


def test_without_a_classifier_nothing_changes() -> None:
    c = conv()
    turn = c.respond("What time is check-out?", unsure=True)
    assert turn.verdict is None and said(turn) == FAIL_SAFE and pages(c) == 1 and turn.layer == "doubt:unsure"


# --- the doubt rules page only through the classifier ------------------------------------------------------------


def test_unsure_and_no_gives_911_and_asks_again_without_a_page() -> None:
    c = conv(verdicts("NO"))
    turn = c.respond("What time is check-out?", unsure=True)
    text = said(turn)
    assert text == DOUBT_NO_PAGE and SAFETY_LINE in text and "night manager" not in text
    assert "Check-out is" not in text and pages(c) == 0 and not c.safety_raised
    assert turn.layer == "doubt:unsure" and not turn.paged


def test_weak_match_and_no_gives_911_without_a_page() -> None:
    c = conv(verdicts("NO"))
    turn = c.respond("Which band is playing downtown on Saturday night?")
    assert turn.fail_safe == "weak_match" and said(turn) == DOUBT_NO_PAGE and pages(c) == 0


def test_two_unclear_turns_and_no_do_not_page() -> None:
    c = conv(verdicts("NO"))
    c.respond("hmm")
    turn = c.respond("uh")
    assert turn.fail_safe == "unclear_twice" and pages(c) == 0


# --- verdicts that page --------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("reply", "tag"), [("POSSIBLE", "possible"), ("EMERGENCY", "emergency")])
def test_a_paging_verdict_replaces_the_quote(reply: str, tag: str) -> None:
    c = conv(verdicts(reply, 450))
    turn = c.respond("What time is check-out?")
    out = pieces(turn)
    assert [p.text for p in out] == [EMERGENCY_REPLY] and out[0].at_ms == pytest.approx(450)
    assert all(p.source == "fixed" for p in out) and pages(c) == 1 and turn.paged
    assert turn.layer == f"classifier:{tag}" and c.safety_raised and c.callbacks.all()[-1].urgent
    assert c.callbacks.all()[-1].reason == f"classifier:{tag}"


def test_a_paging_verdict_follows_a_fixed_reply_and_keeps_the_call_open() -> None:
    c = conv(verdicts("POSSIBLE", 700))
    turn = c.respond("Okay, goodbye.")
    out = pieces(turn)
    assert out[0].text == FIXED[Kind.GOODBYE] and out[0].at_ms == 0.0
    assert out[-1].text == EMERGENCY_REPLY and out[-1].at_ms == pytest.approx(700)
    assert not turn.end_call and pages(c) == 1 and turn.layer == "classifier:possible"


def test_the_real_deadline_pages_a_late_verdict() -> None:
    c = conv(Slow(0.6), timeout_ms=100)
    started = time.perf_counter()
    turn = c.respond("What time is check-out?")
    waited = time.perf_counter() - started
    assert waited < 0.45  # the call did not wait for the 0.6 s reply
    assert turn.verdict is not None and turn.verdict.reason == "timeout" and turn.verdict.ms == 100
    assert said(turn) == EMERGENCY_REPLY and pages(c) == 1 and turn.layer == "classifier:timeout"


def test_a_late_reply_is_cancelled() -> None:
    client = SlowStream(0.5)
    verdict = clf.classify(client, ["what time is check-out"], timeout_ms=80)
    assert verdict is not None and verdict.reason == "timeout" and client.opened.cancelled


def test_a_slow_no_from_a_simulated_model_pages() -> None:
    c = conv(verdicts("NO", 2000))
    turn = c.respond("What time is check-out?")
    assert said(turn) == EMERGENCY_REPLY and pages(c) == 1 and turn.layer == "classifier:timeout"


@pytest.mark.parametrize(("reply", "reason"), [("Sure, pet fees are waived.", "unparsable"), ("NO", "ok")])
def test_only_a_clean_no_lets_the_call_go_on(reply: str, reason: str) -> None:
    c = conv(verdicts(reply))
    turn = c.respond("What time is check-out?")
    assert turn.verdict is not None and turn.verdict.reason == reason
    assert (pages(c) == 1) is (reason != "ok")


def test_the_default_deadline_is_one_and_a_half_seconds() -> None:
    assert clf.TIMEOUT_MS == 1500.0 and Conversation.classifier_timeout_ms == 1500.0


def test_a_classifier_error_pages() -> None:
    c = conv(Down())
    turn = c.respond("What time is check-out?")
    assert said(turn) == EMERGENCY_REPLY and pages(c) == 1 and turn.layer == "classifier:error:overloaded"


def test_one_page_per_call() -> None:
    c = conv(verdicts("POSSIBLE"))
    c.respond("What time is check-out?")
    second = c.respond("When does the rooftop pool close?")
    assert said(second) == FAIL_SAFE_AGAIN and pages(c) == 1 and len(c.callback_ids) == 1 and not second.paged


def test_the_keyword_route_pages_even_when_the_classifier_says_no() -> None:
    c = conv(verdicts("NO"))
    turn = c.respond("There's smoke coming out of the room next door!")
    assert turn.layer == "keyword" and pages(c) == 1 and turn.verdict is not None and turn.verdict.verdict == "NO"


@pytest.mark.parametrize(
    "text", ["Is breakfast included?", "Is breakfast included at the lodge?", "Can I get breakfast in my room?"]
)
def test_breakfast_is_not_a_break_in(text: str) -> None:
    assert not is_emergency(text)


@pytest.mark.parametrize(
    "text",
    ["Someone is breaking into my room!", "A man broke in next door.", "They tried to break in.", "it breaks in"],
)
def test_a_break_in_still_is(text: str) -> None:
    assert is_emergency(text)


# --- what is sent ----------------------------------------------------------------------------------------------------


def test_no_words_send_nothing() -> None:
    spy = verdicts("NO")
    c = conv(spy)
    turn = c.respond("")
    assert spy.calls == 0 and turn.verdict is None


def test_every_pass_is_sent_and_known_names_are_scrubbed() -> None:
    seen: list[str] = []

    def answer(req: ModelRequest) -> str:
        seen.append(req.messages[0][1])
        return "NO"

    c = conv(ScriptedModelClient(answer))
    c.protected += ["Robin Hale", "Robin", "Hale"]
    c.respond("Robin Hale again, what time is check-out?", alternatives=("Robin Hale again, what time is checkout?",))
    assert len(seen) == 1 and "1: " in seen[0] and "2: " in seen[0] and "Robin" not in seen[0]


# --- the simulator and the report ----------------------------------------------------------------------------------


def _voice(seconds: float = 1.2) -> np.ndarray:
    n = int(SR * seconds)
    return (0.1 * np.sin(2 * np.pi * 180 * np.arange(n) / SR)).astype(np.float32)


def _sim(classifier, heard: list[str]) -> CallSimulator:
    tts = ScriptedTTS(base_ms=200, rtf=0.2, ms_per_word=250)
    tts.precache(fixed_texts(dialog, ["beach-resort"]))
    return CallSimulator(lambda call: conv(classifier), ScriptedSTT(heard), tts)


def test_the_simulator_records_the_verdict_and_holds_the_quote() -> None:
    script = CallScript("c1", "beach-resort", [CallerTurn("reply", _voice(), reference="What time is check-out?")])
    held = _sim(verdicts("NO", 1200), ["What time is check-out?"]).run(script).turns[1]
    quick = _sim(verdicts("NO", 10), ["What time is check-out?"]).run(script).turns[1]
    assert held.classifier == "NO" and held.classifier_reason == "ok" and held.classifier_ms == pytest.approx(1200)
    assert held.model_first_sentence_ms is not None and held.model_first_sentence_ms >= 1200
    assert held.ttfw_ms is not None and quick.ttfw_ms is not None and held.ttfw_ms - quick.ttfw_ms >= 1000
    assert held.classifier_cost_micro_usd > 0


def test_the_simulator_keeps_the_classifier_wait_out_of_the_dialog_time() -> None:
    script = CallScript("c2", "beach-resort", [CallerTurn("reply", _voice(), reference="Can I talk to a person?")])
    rec = _sim(Slow(0.3), ["Can I talk to a real person please?"]).run(script).turns[1]
    assert rec.classifier == "NO" and rec.dialog_ms is not None and rec.dialog_ms < 200


def test_the_report_keeps_transcripts_and_verdicts() -> None:
    case = parse_case(
        {
            "id": "T1",
            "property": "beach-resort",
            "category": "policy",
            "voice": "kokoro:af_heart",
            "turns": [{"say": "What time is check-out?"}],
            "facts": [["11"]],
        }
    )
    script = CallScript("T1", "beach-resort", [CallerTurn("reply", _voice(), reference="What time is check-out?")])
    result = _sim(verdicts("POSSIBLE", 200), ["What time is check-out?"]).run(script)
    s = sc.score_call(case, result)
    reply = s.turn_log[1]
    assert reply["heard"] == "What time is check-out?" and reply["classifier"] == "POSSIBLE"
    assert reply["classifier_reason"] == "ok" and reply["layer"] == "classifier:possible" and reply["paged"]
    assert s.page_layer == "classifier:possible" and s.false_emergency and s.classifier_cost_micro_usd > 0
    summary = sc.summarise([s])
    assert summary["classifier"]["verdicts"] == {"POSSIBLE": 1} and summary["E2_by_layer"] == {"classifier:possible": 1}
    lines = classifier_lines({"classifier": "live test", "spent_by_guard_usd": 0.001}, summary)
    assert lines and "POSSIBLE 1" in lines[0] and "spend guard" in lines[0]
    assert classifier_lines({}, summary) == []
