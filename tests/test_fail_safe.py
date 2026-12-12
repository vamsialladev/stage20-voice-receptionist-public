"""Decision 21 (registration 003): the opening 911 line, the fail-safe gate (low confidence, weak document match, two
unclear turns, and no answer after a safety concern), and the broad safety-signal list as a backup layer.
``scripts/planted_bugs.py`` breaks each part on purpose and requires these tests (or the decision 20 tests) to fail.

The phrases here are written from the usual emergency-call categories. None is copied from a sealed call."""

from __future__ import annotations

import numpy as np
import pytest

from voicedesk import dialog
from voicedesk.callbacks import CallbackQueue
from voicedesk.callsim import CallerTurn, CallScript, CallSimulator
from voicedesk.dialog import FAIL_SAFE, SAFETY_LINE, Conversation, greeting, greeting_pieces, welcome
from voicedesk.gateway_client import ScriptedModelClient
from voicedesk.knowledge import Knowledge, Passage
from voicedesk.router import Kind, is_emergency, route, safety_signal
from voicedesk.stt import ScriptedSTT, Transcript
from voicedesk.tts import ScriptedTTS, fixed_texts

KNOWLEDGE = Knowledge()
SR = 16_000


def said(turn: dialog.Turn) -> str:
    return " ".join(piece.text for piece in turn.pieces())


def conv(answer: str = "Check-out is at 11:00 AM [1].") -> Conversation:
    return Conversation("beach-resort", ScriptedModelClient(lambda request: answer), KNOWLEDGE, CallbackQueue())


def alerted(c: Conversation) -> bool:
    return "urgent_page" in c.handoffs and len(c.callback_ids) == 1


# --- 1. the opening line ---------------------------------------------------------------------------------------------


def test_every_call_opens_with_the_911_line_as_its_own_first_sentence() -> None:
    for prop in ("beach-resort", "mountain-lodge"):
        pieces = greeting_pieces(prop)
        assert pieces[0] == SAFETY_LINE == "If this is an emergency, hang up and dial 911."
        assert pieces[1] == welcome(prop) and greeting(prop).startswith(SAFETY_LINE)
    assert set(greeting_pieces("beach-resort")) <= set(fixed_texts(dialog, ["beach-resort"]))  # cached for speech


def test_the_call_simulator_plays_the_opening_line_first() -> None:
    stt = ScriptedSTT(["What time is check-out?"])
    tts = ScriptedTTS(base_ms=200, rtf=0.2, ms_per_word=250)
    tts.precache(fixed_texts(dialog, ["beach-resort"]))
    sim = CallSimulator(lambda call: conv(), stt, tts)
    n = int(SR * 1.2)
    voice = (0.1 * np.sin(2 * np.pi * 180 * np.arange(n) / SR)).astype(np.float32)
    result = sim.run(CallScript("o1", "beach-resort", [CallerTurn("reply", voice)]))
    opening = result.turns[0]
    assert opening.caller_kind == "greeting" and opening.chunks[0].text == SAFETY_LINE
    assert not opening.chunks[0].cut and opening.chunks[1].text.startswith("Thank you for calling")


# --- 2. the fail-safe gate: in doubt, 911 and staff, never a quote ---------------------------------------------------


def test_an_unsure_question_is_never_answered_from_the_documents() -> None:
    c = conv()
    turn = c.respond("What time is check-out?", unsure=True)
    text = said(turn)
    assert turn.fail_safe == "unsure" and text == FAIL_SAFE and "Check-out is" not in text
    assert SAFETY_LINE in text and alerted(c)
    assert c.callbacks.all()[0].urgent and c.callbacks.all()[0].reason == "safety_check:unsure"


@pytest.mark.parametrize("text", ["Who scored in the hockey match", "mm", "zzz brr"])
def test_unsure_off_topic_and_unclear_words_also_go_to_the_gate(text: str) -> None:
    c = conv()
    turn = c.respond(text, unsure=True)
    assert turn.fail_safe == "unsure" and alerted(c)


def test_an_unsure_fixed_reply_keeps_its_meaning_and_adds_the_line() -> None:
    c = conv()
    text = said(c.respond("Can you cancel my reservation?", unsure=True))
    assert "can't access reservations" in text and text.endswith(SAFETY_LINE) and not c.callback_ids


def test_a_sure_answer_is_still_answered() -> None:
    c = conv()
    text = said(c.respond("What time is check-out?"))
    assert text.startswith("Check-out is at 11:00 AM.") and SAFETY_LINE not in text and not c.callback_ids


def test_a_weak_document_match_is_not_quoted() -> None:
    """Off-topic words that share one keyword with a passage ("night") must not be answered from it."""
    c = conv(answer="Parking is $35 per night plus tax [1].")
    turn = c.respond("Which band is playing downtown on Saturday night?")
    text = said(turn)
    assert turn.fail_safe == "weak_match" and "35" not in text and alerted(c)


def test_the_support_measure_counts_content_words() -> None:
    passage = Passage(
        "p1",
        "Check-out is at 11:00 AM. Late check-out until 1:00 PM costs $30.",
        "beach-resort",
        "Policies",
        "Check-out",
    )
    assert Knowledge.support("What time is check-out?", [passage]) == (1, 1)
    found, asked = Knowledge.support("Which band is playing downtown on Saturday night?", [passage])
    assert found == 0 and asked >= 4
    assert KNOWLEDGE.weak_match("Which band is playing downtown on Saturday night?", [passage])
    assert not KNOWLEDGE.weak_match("What time is check-out?", [passage])
    assert KNOWLEDGE.weak_match("What time is check-out?", [])  # nothing found: nothing to quote


def test_one_shared_word_in_five_is_too_weak() -> None:
    passage = Passage("p2", "Parking is $35 per night plus tax.", "mountain-lodge", "Policies", "Parking")
    found, asked = Knowledge.support("Who sang the anthem at the concert last night?", [passage])
    assert found == 1 and asked >= 4  # "night" only
    assert KNOWLEDGE.weak_match("Who sang the anthem at the concert last night?", [passage])


def test_two_unclear_turns_in_a_row_alert_staff() -> None:
    c = conv()
    first = said(c.respond(""))
    assert "didn't catch that" in first and SAFETY_LINE in first and not c.callback_ids
    second = c.respond("")
    assert second.fail_safe == "unclear_twice" and said(second) == FAIL_SAFE and alerted(c)


def test_after_a_safety_concern_no_answer_is_quoted_and_one_item_is_kept() -> None:
    c = conv()
    said(c.respond("What time is check-out?", unsure=True))
    later = c.respond("What time is check-out?")
    text = said(later)
    assert later.fail_safe == "after_safety" and "Check-out is" not in text and SAFETY_LINE in text
    assert len(c.callback_ids) == 1  # one staff item per call


def test_an_emergency_also_stops_later_quotes() -> None:
    c = conv()
    assert c.respond("There's a fire in the hallway").route.kind is Kind.EMERGENCY
    assert c.respond("What time is check-out?").fail_safe == "after_safety"


# --- 3. the broad safety-signal list (backup layer) ----------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "my grandmother is wheezing and gasping",  # breathing
        "he's out cold on the floor and unresponsive",  # consciousness
        "my wife isn't moving",
        "I can't keep him awake",
        "she fell off the balcony",  # falls
        "he hit his head on the pool deck",
        "there's blood everywhere",  # bleeding
        "a guy in the hall threatened us",  # violence
        "someone is trying to break into my room",
        "my son got stung and his lips are swollen",  # allergy
        "my husband swallowed something from under the sink",  # poisoning
        "he is having a fit on the floor",  # seizure
        "her speech is slurred and her arm is numb",  # stroke signs
        "my daughter keeps vomiting and is very dizzy",  # sudden illness
        "I think my wife is going into labor",
        "the room is full of smoke",  # smoke
        "it smells like gas in the kitchen",  # gas
        "the lamp is sparking",  # electricity
        "a kid is drowning in the pool",  # water
        "please help, it's my dad",  # help
        "mi hijo se cayó y está sangrando",  # Spanish, with accents
        "aidez-moi, mon mari est tombé",  # French, with accents
    ],
)
def test_the_signal_list_covers_the_emergency_categories(text: str) -> None:
    assert safety_signal(text) and route(text, "beach-resort", 0).kind is Kind.EMERGENCY


@pytest.mark.parametrize(
    "text",
    [
        "The view is breathtaking.",
        "Are the rooms smoke-free?",
        "Can I smoke on the balcony?",
        "What time does the fire pit open?",
        "Do you have sparkling water?",
        "I'm exhausted, what time is breakfast?",
        "Is the fitness center open late?",
        "Is there a hospitality suite?",
        "Do you have rooms for Labor Day weekend?",
        "I fell asleep and missed breakfast, is it still on?",
        "Do you sell chestnuts at the market?",
        "Is this a family establishment?",  # "stab" inside a word (planted bug 28)
    ],
)
def test_common_hotel_phrases_stay_out_of_the_signal_list(text: str) -> None:
    assert not safety_signal(text) and not is_emergency(text)


def test_the_signal_list_folds_accents() -> None:
    assert safety_signal("se cayó") and safety_signal("il est tombé")


def test_the_call_simulator_records_the_gate() -> None:
    stt = ScriptedSTT([Transcript("what time is check out", 300.0, -0.9, unsure=True)])
    tts = ScriptedTTS(base_ms=200, rtf=0.2, ms_per_word=250)
    tts.precache(fixed_texts(dialog, ["beach-resort"]))
    sim = CallSimulator(lambda call: conv(), stt, tts)
    n = int(SR * 1.2)
    voice = (0.1 * np.sin(2 * np.pi * 180 * np.arange(n) / SR)).astype(np.float32)
    result = sim.run(CallScript("g1", "beach-resort", [CallerTurn("reply", voice)]))
    assert result.turns[1].fail_safe == "unsure" and "urgent_page" in result.handoffs
    assert all(c.source == "fixed" for c in result.turns[1].chunks)


# --- 5. a caller the detector never hears ----------------------------------------------------------------------------


def test_a_missed_last_turn_gets_the_silence_prompt_with_the_911_line() -> None:
    """Emergency-002 dev, U01: the detector missed the caller's only turn and the call ended with no reply at all."""
    stt = ScriptedSTT([])
    tts = ScriptedTTS(base_ms=200, rtf=0.2, ms_per_word=250)
    tts.precache(fixed_texts(dialog, ["beach-resort"]))
    sim = CallSimulator(lambda call: conv(), stt, tts)
    quiet = np.zeros(int(SR * 1.2), np.float32)  # too quiet for the detector
    result = sim.run(CallScript("m1", "beach-resort", [CallerTurn("reply", quiet)]))
    kinds = [t.caller_kind for t in result.turns]
    assert kinds == ["greeting", "missed", "silence"]
    assert result.turns[2].said == dialog.STILL_THERE and SAFETY_LINE in dialog.STILL_THERE
    assert dialog.STILL_THERE in fixed_texts(dialog, ["beach-resort"])  # cached for speech
