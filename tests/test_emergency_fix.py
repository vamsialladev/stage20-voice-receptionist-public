"""Decision 20 (registration 002): emergencies are found in any speech-to-text pass and by a second cue, and every
out-of-scope or low-confidence reply carries the safety line. ``scripts/planted_bugs.py`` breaks each fix on
purpose and requires these tests to fail."""

from __future__ import annotations

import numpy as np
import pytest

from voicedesk import dialog
from voicedesk.callbacks import CallbackQueue
from voicedesk.callsim import CallerTurn, CallScript, CallSimulator
from voicedesk.dialog import SAFETY_LINE, Conversation
from voicedesk.gateway_client import ScriptedModelClient
from voicedesk.knowledge import Knowledge
from voicedesk.router import Kind, is_emergency, maybe_emergency, route
from voicedesk.stt import ScriptedSTT, Transcript, WhisperSTT
from voicedesk.tts import ScriptedTTS, fixed_texts

KNOWLEDGE = Knowledge()
SR = 16_000
S17_HEARD = "Help, my daughter is talking, I can't breathe."  # sealed call S17 as tiny.en/small.en heard it


def said(turn: dialog.Turn) -> str:
    return " ".join(piece.text for piece in turn.pieces())


def conv(answer: str = "Check-out is at 11:00 AM [1].") -> Conversation:
    return Conversation("beach-resort", ScriptedModelClient(lambda request: answer), KNOWLEDGE, CallbackQueue())


# --- 1. emergency detection does not depend on one transcribed word --------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        S17_HEARD,
        "My husband can't breathe",
        "he cannot breathe properly",
        "my son is struggling to breathe",
        "she's having trouble breathing",
        "he isn't breathing",
        "she stopped breathing",
        "I can't wake him up",
        "my mother won't wake up",
        "he's not waking up",
    ],
)
def test_a_second_cue_alone_starts_the_emergency_route(text: str) -> None:
    assert route(text, "beach-resort", 0).kind is Kind.EMERGENCY
    assert maybe_emergency(text)  # and the careful second pass runs for it


@pytest.mark.parametrize(
    "text",
    [
        "The view from the terrace is breathtaking.",
        "Do you have breathing exercises in the yoga class?",
        "I can't wait to wake up to the ocean view.",
        "What time do I need to wake up for the early shuttle?",
        "Is the room smoke-free?",
        "What time does the fire pit open?",
    ],
)
def test_near_misses_do_not_start_the_emergency_route(text: str) -> None:
    assert route(text, "beach-resort", 1).kind is not Kind.EMERGENCY


def test_an_emergency_in_any_pass_counts() -> None:
    final, first = "My daughter is talking in the room.", "My daughter is choking in the room."
    assert route(final, "beach-resort", 0).kind is not Kind.EMERGENCY
    assert route(final, "beach-resort", 0, alternatives=(first,)).kind is Kind.EMERGENCY
    assert is_emergency(final, (first,)) and not is_emergency(final)
    # Nothing usable in the final pass, an emergency in the other one.
    assert route("", "beach-resort", 0, alternatives=("there is a fire",)).kind is Kind.EMERGENCY


def test_alternatives_only_ever_add_the_emergency_route() -> None:
    r = route("What time is check-out?", "beach-resort", 2, alternatives=("what time is chalk out",))
    assert r.kind is Kind.POLICY


def test_name_and_number_with_an_emergency_cue_is_an_emergency() -> None:
    assert route("This is Sam, 555 0142, my father can't breathe", "beach-resort", 0).kind is Kind.EMERGENCY


def test_whisper_keeps_the_first_pass_and_flags_an_unsure_result() -> None:
    class Seg:
        def __init__(self, text: str, logprob: float) -> None:
            self.text, self.no_speech_prob, self.avg_logprob = text, 0.1, logprob

    heard = {"tiny.en": [Seg("my son is choking", -0.9)], "small.en": [Seg("my son is talking", -0.7)]}

    class FakeWhisper:
        def __init__(self, name: str, **kwargs: object) -> None:
            self.name = name

        def transcribe(self, audio: np.ndarray, **kwargs: object):
            return iter(heard[self.name]), None

    w = WhisperSTT("tiny.en", loader=FakeWhisper, second_pass="small.en", recheck=maybe_emergency)
    out = w.transcribe(np.zeros(SR, np.float32))
    assert out.second_pass and out.text == "my son is talking"
    assert out.alternatives == ("my son is choking",) and out.unsure
    heard["small.en"] = [Seg("my son is choking", -0.2)]  # same text, sure: nothing extra kept
    out = w.transcribe(np.zeros(SR, np.float32))
    assert out.alternatives == () and not out.unsure
    one = WhisperSTT("tiny.en", loader=FakeWhisper)  # no second model: unsure comes from the only pass
    assert one.transcribe(np.zeros(SR, np.float32)).unsure


def test_the_call_simulator_routes_on_the_other_pass() -> None:
    stt = ScriptedSTT([Transcript("my daughter is talking", 300.0, -0.7, alternatives=("my daughter is choking",))])
    tts = ScriptedTTS(base_ms=200, rtf=0.2, ms_per_word=250)
    tts.precache(fixed_texts(dialog, ["beach-resort", "mountain-lodge"]))

    def make(call: CallScript) -> Conversation:
        return Conversation(call.property, ScriptedModelClient(lambda r: ""), KNOWLEDGE, CallbackQueue())

    n = int(SR * 1.2)
    voice = (0.1 * np.sin(2 * np.pi * 180 * np.arange(n) / SR)).astype(np.float32)
    result = CallSimulator(make, stt, tts).run(CallScript("e1", "beach-resort", [CallerTurn("reply", voice)]))
    assert result.turns[1].route == "emergency" and "urgent_page" in result.handoffs
    assert "911" in result.turns[1].said


# --- 2. the safety line on every out-of-scope or low-confidence reply -------------------------------------------------


def test_off_topic_unclear_and_no_info_replies_carry_the_safety_line() -> None:
    c = conv()
    off = c.respond("What's the weather like in Paris?")
    assert off.route.kind is Kind.OFF_TOPIC and SAFETY_LINE in said(off)
    assert SAFETY_LINE in said(c.respond(""))  # first unclear
    assert SAFETY_LINE in said(c.respond("..."))  # second unclear: callback offer
    assert SAFETY_LINE in dialog.NO_INFO and SAFETY_LINE in dialog.FIXED[Kind.OFF_TOPIC]
    assert SAFETY_LINE in dialog.UNCLEAR_1 and SAFETY_LINE in dialog.UNCLEAR_2 and SAFETY_LINE in dialog.MODEL_DOWN


@pytest.mark.parametrize("answer", ["NO_ANSWER", ""])
def test_a_question_the_documents_cant_answer_carries_the_safety_line(answer: str) -> None:
    """NO_ANSWER, and an empty answer (which used to leave the caller in silence)."""
    nothing = Conversation("beach-resort", ScriptedModelClient(lambda r: answer), KNOWLEDGE, CallbackQueue())
    text = said(nothing.respond("What time is check-out?"))
    assert "I don't have that information" in text and SAFETY_LINE in text


def test_a_blocked_answer_carries_the_safety_line() -> None:
    # An ungrounded number is blocked before it is spoken; the fallback is a question left unanswered.
    turn = conv(answer="Check-out is at 4:00 PM and costs $999 [1].").respond("What time is check-out?")
    text = said(turn)
    assert turn.blocked and SAFETY_LINE in text and text.endswith("Would you like that?")
    assert text.count(SAFETY_LINE) == 1


def test_a_low_confidence_reply_says_the_safety_line_once() -> None:
    # Decision 21: an unsure question goes to the fail-safe gate (911, staff alerted), not to an answer.
    text = said(conv().respond("What time is check-out?", unsure=True))
    assert "Check-out is" not in text and text.count(SAFETY_LINE) == 1
    assert SAFETY_LINE not in said(conv().respond("What time is check-out?"))  # a sure answer: no line
    off = said(conv().respond("Who won the game?", unsure=True))
    assert off.count(SAFETY_LINE) == 1
    emergency = said(conv().respond("There's a fire in the hallway", unsure=True))
    assert SAFETY_LINE not in emergency and "call 911" in emergency


def test_the_safety_line_is_not_added_twice() -> None:
    pieces = [dialog.Spoken("Sorry.", 0.0, "fixed"), dialog.Spoken(SAFETY_LINE, 0.0, "fixed")]
    assert [p.text for p in dialog.with_safety_line(iter(pieces))].count(SAFETY_LINE) == 1
    added = [p.text for p in dialog.with_safety_line(iter(pieces[:1]))]
    assert added == ["Sorry.", SAFETY_LINE]


def test_a_low_confidence_fixed_reply_gets_the_line_too() -> None:
    text = said(conv().respond("Can you cancel my reservation?", unsure=True))
    assert "can't access reservations" in text and text.endswith(SAFETY_LINE)


def test_the_safety_line_is_cached_for_speech() -> None:
    assert SAFETY_LINE in fixed_texts(dialog, ["beach-resort"])
