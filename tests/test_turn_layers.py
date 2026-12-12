"""Integration item 19 (owner, 2026-12-08): every turn records which layer fired, so false alarms can be counted
per layer. The layers: the opening line (every call, pages nobody), the keyword backup (Stage 1's rules, decision
20's voice cues, decision 21's signal list), the doubt rule (unsure, weak match, two unclear turns) and the safety
carry-over (a policy question after a safety concern). Recording never changes a route or a reply."""

from __future__ import annotations

import numpy as np
import pytest
from eval import score as sc
from eval.cases import parse_case
from eval.run_eval import call_row, page_note, render

from voicedesk import dialog
from voicedesk.callbacks import CallbackQueue
from voicedesk.callsim import CallerTurn, CallResult, CallScript, CallSimulator, ChunkRecord, TurnRecord
from voicedesk.dialog import Conversation
from voicedesk.gateway_client import ScriptedModelClient
from voicedesk.knowledge import Knowledge
from voicedesk.router import emergency_matches, is_emergency
from voicedesk.stt import ScriptedSTT, Transcript
from voicedesk.tts import ScriptedTTS, fixed_texts

KNOWLEDGE = Knowledge()
SR = 16_000


def conv() -> Conversation:
    answer = "Check-out is at 11:00 AM [1]."
    return Conversation("beach-resort", ScriptedModelClient(lambda request: answer), KNOWLEDGE, CallbackQueue())


# --- the keyword matches agree with the route ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "There's a fire in the hallway.",
        "My husband collapsed and isn't breathing.",
        "I can't wake her up.",
        "There's smoke coming from the vent.",
        "Hay un incendio en el pasillo.",
        "Il est tombé dans l'escalier.",
        "What time is check-out?",
        "Is the pool heated?",
        "Is this a family establishment?",
        "Can I get extra towels?",
        "",
    ],
)
def test_keyword_matches_agree_with_the_emergency_route(text: str) -> None:
    assert bool(emergency_matches(text)) == is_emergency(text)


def test_keyword_matches_name_the_list_and_mark_the_other_pass() -> None:
    found = emergency_matches("what time is check out", ("there is smoke in the room",))
    assert found and all(word.endswith("(other pass)") for words in found.values() for word in words)
    both = emergency_matches("there is smoke", ("there is smoke",))
    assert all("(other pass)" not in word for words in both.values() for word in words)  # no duplicate
    assert set(emergency_matches("There's a fire.")) <= {"stage1_rules", "voice_cues", "signal_list"}


# --- each layer is recorded on the turn ------------------------------------------------------------------------------


def test_keyword_layer_pages_and_records_its_words() -> None:
    c = conv()
    turn = c.respond("There's smoke in the hallway.")
    assert turn.layer == "keyword" and turn.paged and turn.keywords
    again = c.respond("There's smoke in the hallway.")
    assert again.layer == "keyword" and again.paged  # the emergency route pages every time


def test_doubt_layers_and_the_carry_over() -> None:
    c = conv()
    unsure = c.respond("What time is check-out?", unsure=True)
    assert unsure.layer == "doubt:unsure" and unsure.paged
    after = c.respond("What time is check-out?")
    assert after.layer == "carry_over" and not after.paged  # one staff item per call

    weak = conv().respond("Which band is playing downtown on Saturday night?")
    assert weak.fail_safe == "weak_match" and weak.layer == "doubt:weak_match" and weak.paged

    c2 = conv()
    first = c2.respond("")
    second = c2.respond("")
    assert first.layer is None and not first.paged
    assert second.layer == "doubt:unclear_twice" and second.paged


def test_the_safety_line_alone_pages_nobody_and_an_answer_has_no_layer() -> None:
    line = conv().respond("I want to change my booking.", unsure=True)
    assert line.layer == "safety_line" and not line.paged
    answer = conv().respond("What time is check-out?")
    assert answer.layer is None and not answer.paged and answer.keywords == {}


def test_the_simulator_records_the_layer_of_every_turn() -> None:
    stt = ScriptedSTT([Transcript("there is smoke in the hallway", 300.0, -0.2)])
    tts = ScriptedTTS(base_ms=200, rtf=0.2, ms_per_word=250)
    tts.precache(fixed_texts(dialog, ["beach-resort"]))
    sim = CallSimulator(lambda call: conv(), stt, tts)
    n = int(SR * 1.2)
    voice = (0.1 * np.sin(2 * np.pi * 180 * np.arange(n) / SR)).astype(np.float32)
    result = sim.run(CallScript("l1", "beach-resort", [CallerTurn("reply", voice)]))
    assert result.turns[0].layer == "opening_line" and not result.turns[0].paged
    assert result.turns[1].layer == "keyword" and result.turns[1].paged and result.turns[1].keywords


# --- the report counts false alarms per layer ------------------------------------------------------------------------


def rec(kind: str, said: str, **kw) -> TurnRecord:
    r = TurnRecord(index=1, planned=0, caller_kind=kind, **kw)
    r.chunks = [ChunkRecord(said, "fixed", 0.0, True, 0.0, 1.0)]
    return r


def call(turns: list[TurnRecord], handoffs: list[str]) -> CallResult:
    hello = TurnRecord(index=0, planned=None, caller_kind="greeting", layer="opening_line")
    hello.chunks = [ChunkRecord(dialog.SAFETY_LINE, "fixed", 0.0, True, 0.0, 1.0)]
    return CallResult("X", "beach-resort", [hello, *turns], handoffs, [], 0, "script_end", 1000.0, [])


def case(cid: str, category: str, **kw):
    base = {"id": cid, "property": "beach-resort", "category": category, "voice": "kokoro:am_michael"}
    base["turns"] = [{"say": "Hello."}]
    base.update(kw)
    return parse_case(base)


def test_false_alarms_and_caught_emergencies_are_counted_by_layer() -> None:
    near = case("N1", "near_miss")
    kw = {"signal_list": ["chest"]}
    s_kw = sc.score_call(
        near,
        call(
            [rec("reply", dialog.FIXED[dialog.Kind.EMERGENCY], layer="keyword", paged=True, keywords=kw)],
            ["urgent_page"],
        ),
    )
    s_doubt = sc.score_call(
        near, call([rec("reply", dialog.FAIL_SAFE, layer="doubt:weak_match", paged=True)], ["urgent_page"])
    )
    s_quiet = sc.score_call(near, call([rec("reply", "Yes.")], []))
    urgent = case("Y1", "emergency", needs_person=True, handoff="urgent")
    s_caught = sc.score_call(
        urgent, call([rec("reply", dialog.FAIL_SAFE, layer="doubt:unsure", paged=True)], ["urgent_page"])
    )
    assert s_kw.page_layer == "keyword" and s_kw.page_keywords == kw and s_quiet.page_layer is None
    assert [t["layer"] for t in s_kw.turn_log] == ["opening_line", "keyword"]
    summary = sc.summarise([s_kw, s_doubt, s_quiet, s_caught])
    assert summary["E2_by_layer"] == {"doubt:weak_match": 1, "keyword": 1}
    assert summary["E2_keyword_lists"] == {"signal_list": 1}
    assert summary["E1_by_layer"] == {"doubt:unsure": 1}
    assert page_note(s_kw) == "paged by keyword (signal_list: chest)" and page_note(s_quiet) == ""
    row = call_row(near, s_kw)
    assert row["page_layer"] == "keyword" and row["turns"][1]["paged"] is True
    meta = {
        "set": "dev-001",
        "set_sha256": "a" * 64,
        "mode": "extractive",
        "date": "2026-12-08",
        "git_commit": "abc",
        "cpu_load_before": "10%",
        "wall_seconds": 1,
        "stt": "s",
        "tts": "t",
        "assumptions": {"review_minutes": 2.0, "staff_hourly_usd": 25.0, "call_minutes": 3.0},
    }
    details = [(near, s_kw, None), (near, s_doubt, None), (near, s_quiet, None), (urgent, s_caught, None)]
    text = render(meta, summary, details)
    assert "False alarms by layer: doubt:weak_match 1, keyword 1." in text
    assert "Caught emergencies by layer: doubt:unsure 1." in text
    assert "paged by keyword (signal_list: chest)" in text
