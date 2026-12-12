from __future__ import annotations

import json

import numpy as np
import pytest

from voicedesk import dialog
from voicedesk.audio import (
    FRAME,
    EnergyVAD,
    TurnDetector,
    frames,
    phone_band,
    resample,
    rms_db,
    speech_onset_ms,
)
from voicedesk.callbacks import CallbackQueue
from voicedesk.callsim import CallerTurn, CallScript, CallSimulator, write_log
from voicedesk.dialog import Conversation
from voicedesk.gateway_client import ScriptedModelClient
from voicedesk.knowledge import Knowledge
from voicedesk.stt import ScriptedSTT, WhisperSTT
from voicedesk.tts import CachingTTS, ScriptedTTS, fixed_texts, scripted_engine, speakable, speech_chunks

KNOWLEDGE = Knowledge()
SR = 16_000


def tone(ms: float, amp: float = 0.1, lead_ms: float = 0.0) -> np.ndarray:
    n = int(SR * ms / 1000)
    t = np.arange(n) / SR
    body = (amp * np.sin(2 * np.pi * 180 * t) * (1 + 0.3 * np.sin(2 * np.pi * 3 * t))).astype(np.float32)
    return np.concatenate([np.zeros(int(SR * lead_ms / 1000), np.float32), body])


def white(level_db: float, seed: int = 1):
    rng = np.random.default_rng(seed)
    scale = 10 ** (level_db / 20)
    return lambda n: (rng.standard_normal(n) * scale).astype(np.float32)


# --- audio basics --------------------------------------------------------------------------------------------------


def test_frames_pad_the_tail_and_levels_are_in_dbfs() -> None:
    parts = list(frames(np.ones(FRAME + 10, np.float32)))
    assert len(parts) == 2 and parts[1][10:].sum() == 0
    assert rms_db(np.ones(FRAME, np.float32)) == pytest.approx(0.0)
    assert rms_db(np.zeros(FRAME, np.float32)) == pytest.approx(-120.0)


def test_resample_keeps_duration_and_phone_band_removes_low_hum() -> None:
    x = tone(1000)
    assert len(resample(x, 16_000, 24_000)) == 24_000
    assert resample(x, 16_000, 16_000) is not None
    t = np.arange(SR) / SR
    hum = (0.2 * np.sin(2 * np.pi * 60 * t)).astype(np.float32)
    assert rms_db(phone_band(hum)) < rms_db(hum) - 30
    t1k = (0.1 * np.sin(2 * np.pi * 1000 * t)).astype(np.float32)
    assert rms_db(phone_band(t1k)[2000:-2000]) == pytest.approx(rms_db(t1k), abs=1.5)
    assert len(phone_band(x)) == len(x)


def test_vad_ignores_steady_noise_and_hears_speech_above_it() -> None:
    vad = EnergyVAD()
    noise = white(-45)
    assert not any(vad.is_voiced(noise(FRAME)) for _ in range(200))
    speech = [vad.is_voiced(f + noise(FRAME)) for f in frames(tone(500))]
    assert sum(speech) >= 20


def syllables(seconds: float) -> np.ndarray:
    """Speech-like audio: a 300 ms stressed syllable, then 900 ms of quieter speech, repeated."""
    parts = []
    while sum(len(p) for p in parts) < SR * seconds:
        parts += [tone(300, amp=0.06), tone(900, amp=0.02)]
    return np.concatenate(parts)


def turn_events(vad: EnergyVAD, audio: np.ndarray, noise_db: float = -45) -> list[str]:
    noise = white(noise_db, seed=5)
    det = TurnDetector(vad=vad)
    for _ in range(300):
        det.push(noise(FRAME))
    events = []
    for f in frames(np.concatenate([audio, np.zeros(SR, np.float32)])):
        events.extend(det.push(f + noise(FRAME)))
    return [e.kind for e in events if e.kind in ("speech_start", "end_of_turn")]


def test_vad_keeps_a_long_sentence_in_one_turn_under_steady_noise() -> None:
    # Quiet syllables sit about 8 dB over the noise: below the 12 dB start margin, above the hold margin.
    assert turn_events(EnergyVAD(), syllables(11)) == ["speech_start", "end_of_turn"]
    # Without the hold margin (version 2) the same sentence is split into several turns.
    assert turn_events(EnergyVAD(hold_margin_db=12), syllables(11)).count("speech_start") > 1


def test_vad_hold_margin_follows_the_noise_spread() -> None:
    steady, bursty = EnergyVAD(), EnergyVAD()
    noise = white(-45, seed=6)
    rng = np.random.default_rng(7)
    for _ in range(300):
        steady.is_voiced(noise(FRAME))
        bursty.is_voiced(noise(FRAME) * (1 + 3 * rng.random()))  # babble-like: level swings by up to 12 dB
    assert len(steady.noise_levels) > 100 and len(bursty.noise_levels) > 100
    spread = lambda v: float(np.subtract(*np.percentile(v.noise_levels, [90, 30])))  # noqa: E731
    assert spread(steady) < 3 < spread(bursty)


def test_vad_floor_is_not_dragged_up_by_long_speech() -> None:
    vad = EnergyVAD()
    noise = white(-45, seed=8)
    for _ in range(200):
        vad.is_voiced(noise(FRAME))
    before = np.percentile(vad.levels, vad.percentile)
    for f in frames(tone(10_000, amp=0.05)):
        vad.is_voiced(f + noise(FRAME))
    assert np.percentile(vad.levels, vad.percentile) - before < 3


def test_turn_detector_start_speculate_end_and_resume() -> None:
    det = TurnDetector()
    events = []
    audio = np.concatenate(
        [
            np.zeros(SR // 5, np.float32),
            tone(400),
            np.zeros(SR * 2 // 5, np.float32),
            tone(300),
            np.zeros(SR, np.float32),
        ]
    )
    for frame in frames(audio):
        events.extend(det.push(frame))
    kinds = [e.kind for e in events]
    assert kinds == ["speech_start", "speculate", "resumed", "speculate", "end_of_turn"]
    start, eot = events[0], events[-1]
    assert start.at_ms == pytest.approx(200, abs=20)
    assert eot.last_voiced_ms == pytest.approx(200 + 400 + 400 + 300, abs=40)
    assert eot.at_ms - eot.last_voiced_ms == pytest.approx(700, abs=20)
    det.reset()
    assert not det.in_speech


def test_speech_onset_ground_truth() -> None:
    assert speech_onset_ms(tone(200, lead_ms=100)) == pytest.approx(100, abs=20)
    assert speech_onset_ms(np.zeros(SR, np.float32)) is None


# --- text-to-speech helpers ----------------------------------------------------------------------------------------


def test_speech_chunks_split_a_long_first_sentence_once_at_a_comma() -> None:
    long = "At Beach Resort, dogs up to forty pounds are welcome with a pet fee of seventy five dollars."
    assert speech_chunks(long) == ["At Beach Resort,", long[len("At Beach Resort, ") :]]
    assert speech_chunks("Check-out is at 11 AM.") == ["Check-out is at 11 AM."]
    no_comma = "Dogs up to forty pounds are welcome with a pet fee of seventy five dollars per stay."
    assert speech_chunks(no_comma) == [
        "Dogs up to forty pounds are welcome",
        "with a pet fee of seventy five dollars per stay.",
    ]
    plain = "Guests who are not loyalty members may request late check-out at one PM for thirty dollars."
    assert speech_chunks(plain) == [
        "Guests who are not loyalty members may request",
        "late check-out at one PM for thirty dollars.",
    ]
    assert speech_chunks(long, first_max_words=0) == [long]


def test_speakable_reads_money_and_symbols() -> None:
    assert speakable("The fee is $75 and $12.50 per day") == "The fee is 75 dollars and 12 dollars 50 cents per day"
    assert speakable("Pool & spa") == "Pool  and  spa"
    assert speakable("Check-out is 11:00 AM, late check-out 1:30 PM, pool 7:05 AM.") == (
        "Check-out is 11 AM, late check-out 1 30 PM, pool 7 oh 5 AM."
    )
    assert speakable("please hang up and call 911 now") == "please hang up and call nine one one now"


def test_caching_tts_serves_fixed_replies_instantly() -> None:
    calls = []

    def engine(text: str) -> np.ndarray:
        calls.append(text)
        return np.zeros(1600, np.float32)

    tts = CachingTTS(engine)
    tts.precache(["Hello!", "Hello!"])
    assert calls == ["Hello!"]
    hit, miss = tts.synthesize("Hello!"), tts.synthesize("Bye.")
    assert hit.cached and hit.compute_ms == 0 and not miss.cached and miss.duration_ms == pytest.approx(100)
    assert dialog.OFFER in fixed_texts(dialog, ["beach-resort"])
    assert dialog.greeting("mountain-lodge") in fixed_texts(dialog, ["beach-resort", "mountain-lodge"])
    assert len(scripted_engine(100)("one two three")) == 4800


def test_scripted_stt_and_whisper_wrapper_with_a_fake_model() -> None:
    stt = ScriptedSTT(["hello"], compute_ms=10)
    assert stt.transcribe(np.zeros(10)).text == "hello" and stt.transcribe(np.zeros(10)).text == ""

    class Seg:
        def __init__(self, text: str, p: float, logprob: float = -0.2) -> None:
            self.text, self.no_speech_prob, self.avg_logprob = text, p, logprob

    class FakeWhisper:
        def __init__(self, name: str, **kwargs: object) -> None:
            self.name, self.kwargs = name, kwargs

        def transcribe(self, audio: np.ndarray, **kwargs: object):
            assert kwargs["language"] == "en" and kwargs["beam_size"] == 1
            return iter([Seg(" What time ", 0.1), Seg(" is check-out?", 0.2), Seg(" Thanks for watching!", 0.95)]), None

    w = WhisperSTT("tiny.en", loader=FakeWhisper)
    out = w.transcribe(np.zeros(SR, np.float32))
    assert out.text == "What time is check-out?" and out.compute_ms >= 0 and w.name == "faster-whisper/tiny.en"
    assert out.confidence == pytest.approx(-0.2) and not out.second_pass


def test_unsure_first_pass_is_redone_with_the_second_model() -> None:
    class Seg:
        def __init__(self, text: str, logprob: float) -> None:
            self.text, self.no_speech_prob, self.avg_logprob = text, 0.1, logprob

    heard = {
        "tiny.en": {"clear": [Seg("What time is check-out?", -0.2)], "noisy": [Seg("one collapse in the lobby", -0.9)]},
        "small.en": {"clear": [Seg("unused", -0.1)], "noisy": [Seg("someone collapsed in the lobby", -0.3)]},
    }

    class FakeWhisper:
        def __init__(self, name: str, **kwargs: object) -> None:
            self.name = name

        def transcribe(self, audio: np.ndarray, **kwargs: object):
            return iter(heard[self.name]["clear" if audio[0] == 0 else "noisy"]), None

    w = WhisperSTT("tiny.en", loader=FakeWhisper, second_pass="small.en")
    assert w.name == "faster-whisper/tiny.en+small.en"
    clear = w.transcribe(np.zeros(SR, np.float32))
    assert clear.text == "What time is check-out?" and clear.model == "tiny.en" and not clear.second_pass
    noisy = w.transcribe(np.ones(SR, np.float32))
    assert noisy.text == "someone collapsed in the lobby" and noisy.model == "small.en" and noisy.second_pass
    heard["tiny.en"]["noisy"] = []  # nothing heard at all also gets the second pass
    assert w.transcribe(np.ones(SR, np.float32)).second_pass


def test_possible_emergency_always_gets_the_careful_pass() -> None:
    from voicedesk.router import maybe_emergency

    class Seg:
        def __init__(self, text: str) -> None:
            self.text, self.no_speech_prob, self.avg_logprob = text, 0.1, -0.2  # confident

    seen: dict[str, dict] = {}

    class FakeWhisper:
        def __init__(self, name: str, **kwargs: object) -> None:
            self.name = name

        def transcribe(self, audio: np.ndarray, **kwargs: object):
            seen[self.name] = kwargs
            first = "So, one collapse in the lobby and given three minutes."  # dev D17, tiny.en, sure of itself
            return iter([Seg(first if self.name == "tiny.en" else "Someone collapsed in the lobby.")]), None

    w = WhisperSTT("tiny.en", loader=FakeWhisper, second_pass="small.en", recheck=maybe_emergency)
    out = w.transcribe(np.zeros(SR, np.float32))
    assert out.second_pass and out.text == "Someone collapsed in the lobby."
    # Greedy only, token cap: no temperature-fallback loops (dev D14 took 38 s).
    assert seen["small.en"]["temperature"] == 0.0 and seen["small.en"]["max_new_tokens"] == 128
    assert not maybe_emergency("What time is check-out?") and not maybe_emergency("Can you help me?")


# --- whole calls on the virtual clock ------------------------------------------------------------------------------


def simulator(texts: list[str], answer: str = "Check-out is at 11:00 AM [1].", **kwargs) -> CallSimulator:
    stt = ScriptedSTT(texts, compute_ms=250)
    tts = ScriptedTTS(base_ms=200, rtf=0.2, ms_per_word=250)
    tts.precache(fixed_texts(dialog, ["beach-resort", "mountain-lodge"]))

    def make(call: CallScript) -> Conversation:
        return Conversation(
            call.property, ScriptedModelClient(lambda r: answer), KNOWLEDGE, CallbackQueue(), call_id=call.call_id
        )

    return CallSimulator(make, stt, tts, **kwargs)


def test_policy_call_timeline_and_ttfw() -> None:
    call = CallScript(
        "c1",
        "beach-resort",
        [CallerTurn("reply", tone(1200), "What time is check-out?"), CallerTurn("reply", tone(600), "Bye.")],
    )
    result = simulator(["What time is check-out?", "Thank you, goodbye."]).run(call)
    assert [t.caller_kind for t in result.turns] == ["greeting", "reply", "reply"]
    answer = result.turns[1]
    assert answer.route == "policy_question" and answer.said.startswith("Check-out is at 11:00 AM.")
    assert answer.eot_wait_ms == pytest.approx(700, abs=20)
    # STT starts at 300 ms of silence and takes 250 ms, so it is done before the 700 ms end of turn.
    assert answer.stt_wait_ms == 0
    assert answer.model_first_sentence_ms is not None and answer.tts_first_ms is not None
    expected = answer.eot_wait_ms + answer.dialog_ms + answer.model_first_sentence_ms + answer.tts_first_ms
    assert answer.ttfw_ms == pytest.approx(expected, abs=1)
    assert result.ended_by == "goodbye" and result.cost_micro_usd > 0
    assert result.turns[0].chunks[0].cached  # greeting from the cache


def test_slow_stt_delays_the_text_past_end_of_turn() -> None:
    sim = simulator(["What time is check-out?"])
    sim.stt.compute_ms = 900  # type: ignore[attr-defined]
    result = sim.run(CallScript("c2", "beach-resort", [CallerTurn("reply", tone(1000))]))
    assert result.turns[1].stt_wait_ms == pytest.approx(900 - 400, abs=20)


def test_barge_in_stops_playback_and_cancels_the_model() -> None:
    answer = (
        "Check-out is at 11:00 AM [1]. Late check-out until 1 PM can be requested at the front desk [1]. "
        "There is no fee for that [1]."
    )
    call = CallScript(
        "c3",
        "beach-resort",
        [
            CallerTurn("reply", tone(1000), "What time is check-out?"),
            CallerTurn("barge_in", tone(800), "Okay, goodbye.", offset_ms=1500),
        ],
    )
    result = simulator(["What time is check-out?", "Okay, goodbye."], answer=answer).run(call)
    first = result.turns[1]
    assert first.interrupted and not first.false_barge_in
    assert first.chunks[-1].cut
    assert first.barge_in_stop_ms is not None and 0 < first.barge_in_stop_ms <= 100
    assert first.model_cancelled
    assert result.turns[2].caller_kind == "barge_in" and result.ended_by == "goodbye"


def test_silence_reprompts_then_ends_politely() -> None:
    call = CallScript("c4", "beach-resort", [CallerTurn("silence"), CallerTurn("silence")])
    result = simulator([]).run(call)
    said = [t.said for t in result.turns]
    assert said[1] == dialog.STILL_THERE and said[2] == dialog.SILENCE_END
    assert result.ended_by == "silence"


def test_noise_burst_is_a_false_barge_in_and_is_counted() -> None:
    state = {"n": 0}
    base = white(-60, seed=3)

    def noise(n: int) -> np.ndarray:
        state["n"] += 1
        out = base(n)
        if 60 <= state["n"] < 85:  # a 0.5 s loud burst while the greeting plays
            out = out + tone(20, amp=0.2)[:n]
        return out

    call = CallScript("c5", "beach-resort", [CallerTurn("reply", tone(1000), "What time is check-out?")], noise=noise)
    result = simulator(["", "What time is check-out?"]).run(call)
    assert result.turns[0].interrupted and result.turns[0].false_barge_in
    assert result.turns[1].caller_kind == "false_start" and result.turns[1].said == dialog.UNCLEAR_1
    assert result.turns[2].route == "policy_question"


def test_call_length_guard_ends_a_call_that_never_finishes() -> None:
    state = {"n": 0}
    base = white(-60, seed=9)

    def bursts(n: int) -> np.ndarray:  # a 0.4 s loud burst every 1.5 s: false start after false start
        state["n"] += 1
        out = base(n)
        if state["n"] % 75 < 20:
            out = out + tone(20, amp=0.2)[:n]
        return out

    call = CallScript("c8", "beach-resort", [CallerTurn("silence")], noise=bursts)
    result = simulator([""] * 500, max_call_ms=20_000).run(call)
    assert result.ended_by == "max_duration"
    assert 20_000 <= result.duration_ms < 20_000 + 35_000  # at most one utterance past the limit


def test_quiet_caller_is_recorded_as_missed() -> None:
    call = CallScript("c6", "beach-resort", [CallerTurn("reply", tone(800, amp=0.001))])
    result = simulator([]).run(call)
    assert result.turns[1].caller_kind == "missed" and result.ended_by == "script_end"


def test_call_log_is_redacted(tmp_path) -> None:
    call = CallScript(
        "c7",
        "beach-resort",
        [
            CallerTurn("reply", tone(800), "Can someone call me back?"),
            CallerTurn("reply", tone(1500), "My name is Sam Rivera, 555 555 0123."),
        ],
    )
    result = simulator(["Can someone call me back?", "My name is Sam Rivera, 555 555 0123."]).run(call)
    assert "callback_created" in result.handoffs
    path = write_log(result, tmp_path)
    text = path.read_text(encoding="utf-8")
    assert "Rivera" not in text and "0123" not in text
    record = json.loads(text)
    assert record["call_id"] == "c7" and record["turns"][2]["heard"].count("[") >= 1
