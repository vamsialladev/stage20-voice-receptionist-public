"""Run one simulated phone call through the whole pipeline on a virtual clock.

The caller's side is audio in 20 ms frames (speech mixed with a noise bed). The receptionist's side is the real
pipeline: voice detection, end of turn, speech-to-text, the dialog (router, search, model, checks) and
text-to-speech. Compute times for speech-to-text, the dialog and text-to-speech are measured on this machine; model
timing comes from the model client (simulated for the scripted model, measured for the live one). Nothing sleeps:
the clock jumps by the measured times, so a 2-minute call runs in seconds plus compute.

Timeline rules:
- Transcription starts speculatively after 300 ms of silence and is thrown away if the caller goes on; the text is
  ready at ``max(end of turn, speculation start + STT compute)``.
- Text-to-speech runs one chunk at a time; a chunk plays when its audio is ready and the previous chunk has ended.
- While the receptionist talks, the caller's channel keeps going through the voice detector. A detected speech
  start stops playback at the next frame and cancels the model stream (barge-in). If no caller speech was planned
  there, it is a false barge-in, counted.
- Echo of the receptionist's own voice on the caller channel is not simulated (a phone adapter would need echo
  cancellation; see the README's limitations).
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from voicedesk.audio import FRAME, FRAME_MS, Event, TurnDetector, speech_onset_ms
from voicedesk.dialog import Conversation, Spoken, Turn, greeting_pieces
from voicedesk.policy.pii import scrub_text
from voicedesk.router import Kind, Route
from voicedesk.stt import SpeechToText
from voicedesk.tts import TextToSpeech, speech_chunks

PRE_ROLL_MS = 200
SILENCE_TIMEOUT_MS = 6_000
MAX_UTTERANCE_MS = 30_000
MAX_CALL_MS = 240_000  # virtual time; no scripted call is longer than about 90 s
GAP_MS = 600


@dataclass
class CallerTurn:
    kind: str  # reply | barge_in | silence
    audio: np.ndarray | None = None  # 16 kHz float32, already mixed with this call's noise
    reference: str = ""  # what the caller says (script text), for WER
    gap_ms: float = GAP_MS  # reply: pause after the receptionist stops
    offset_ms: float = 0.0  # barge_in: start, after the receptionist's first audio of the previous turn


@dataclass
class CallScript:
    call_id: str
    property: str
    turns: list[CallerTurn]
    noise: Callable[[int], np.ndarray] | None = None  # bed on the caller channel; None = near-silent line


@dataclass
class ChunkRecord:
    text: str
    source: str
    tts_ms: float
    cached: bool
    play_start_ms: float
    play_end_ms: float
    cut: bool = False


@dataclass
class TurnRecord:
    index: int
    planned: int | None  # index into CallScript.turns, None for a false start or the greeting
    caller_kind: str  # greeting | reply | barge_in | silence | false_start
    heard: str = ""
    route: str = ""
    injection: bool = False
    chunks: list[ChunkRecord] = field(default_factory=list)
    interrupted: bool = False
    false_barge_in: bool = False
    barge_in_stop_ms: float | None = None
    last_voiced_ms: float | None = None
    eot_wait_ms: float | None = None
    stt_ms: float | None = None
    stt_second_pass: bool = False
    stt_unsure: bool = False  # the final transcript was still low-confidence (decision 20)
    fail_safe: str | None = None  # why the fail-safe gate took the turn, if it did (decision 21)
    # Integration item 19: the layer behind the turn's safety reply ("opening_line", "keyword", "doubt:<reason>",
    # "carry_over", "safety_line", "silence_prompt"), whether this turn paged staff, and the keyword matches.
    layer: str | None = None
    paged: bool = False
    keywords: dict[str, list[str]] = field(default_factory=dict)
    # Decision 24: the live classifier's verdict, why (ok | timeout | unparsable | error:<kind>), its time and cost.
    classifier: str | None = None
    classifier_reason: str | None = None
    classifier_ms: float | None = None
    classifier_cost_micro_usd: int = 0
    stt_wait_ms: float | None = None
    dialog_ms: float | None = None
    model_first_sentence_ms: float | None = None
    tts_first_ms: float | None = None
    ttfw_ms: float | None = None
    blocked: list[str] = field(default_factory=list)
    citations: list[int] = field(default_factory=list)
    model_cost_micro_usd: int = 0
    model_tokens: tuple[int, int] = (0, 0)
    model_cancelled: bool = False

    @property
    def said(self) -> str:
        return " ".join(c.text for c in self.chunks)


@dataclass
class CallResult:
    call_id: str
    property: str
    turns: list[TurnRecord]
    handoffs: list[str]
    callback_ids: list[str]
    injections: int
    ended_by: str
    duration_ms: float
    protected: list[str]

    @property
    def model_cost_micro_usd(self) -> int:
        return sum(t.model_cost_micro_usd for t in self.turns)

    @property
    def classifier_cost_micro_usd(self) -> int:
        """Reported calls only; a reply cancelled at the deadline is settled by the gateway's ledger, not here."""
        return sum(t.classifier_cost_micro_usd for t in self.turns)

    @property
    def cost_micro_usd(self) -> int:
        return self.model_cost_micro_usd + self.classifier_cost_micro_usd

    def log_record(self) -> dict[str, Any]:
        """One redacted record for the call log: the caller's details never reach disk."""
        names = tuple(self.protected)
        turns = []
        for t in self.turns:
            row = asdict(t)
            row["heard"] = scrub_text(t.heard, names)
            for c in row["chunks"]:
                c["text"] = scrub_text(c["text"], names)
            turns.append(row)
        return {
            "schema": 1,
            "call_id": self.call_id,
            "property": self.property,
            "ended_by": self.ended_by,
            "duration_ms": round(self.duration_ms),
            "model_cost_micro_usd": self.model_cost_micro_usd,
            "classifier_cost_micro_usd": self.classifier_cost_micro_usd,
            "handoffs": self.handoffs,
            "callback_ids": self.callback_ids,
            "injections": self.injections,
            "turns": turns,
        }


class Line:
    """The caller's channel: a noise bed plus scheduled caller audio, recorded as it is read."""

    def __init__(self, noise: Callable[[int], np.ndarray] | None) -> None:
        rng = np.random.default_rng(0)
        self._noise = noise or (lambda n: (rng.standard_normal(n) * 1e-4).astype(np.float32))
        self.scheduled: list[tuple[float, np.ndarray, int]] = []
        self.recording: list[np.ndarray] = []

    def schedule(self, start_ms: float, audio: np.ndarray, planned: int) -> None:
        self.scheduled.append((start_ms, np.asarray(audio, dtype=np.float32), planned))

    def frame(self, t_ms: float) -> np.ndarray:
        frame = self._noise(FRAME).astype(np.float32)
        start = round(t_ms * 16)
        for s_ms, audio, _ in self.scheduled:
            a0 = start - round(s_ms * 16)
            if a0 + FRAME <= 0 or a0 >= len(audio):
                continue
            lo, hi = max(a0, 0), min(a0 + FRAME, len(audio))
            frame[lo - a0 : hi - a0] += audio[lo:hi]
        self.recording.append(frame)
        return frame

    def planned_at(self, t_ms: float) -> int | None:
        """Which planned caller turn is audible at ``t_ms`` (allowing one frame of slack)."""
        for s_ms, audio, planned in self.scheduled:
            if s_ms - FRAME_MS <= t_ms <= s_ms + len(audio) / 16 + FRAME_MS:
                return planned
        return None

    def true_onset(self, planned: int) -> float | None:
        for s_ms, audio, p in self.scheduled:
            if p == planned:
                onset = speech_onset_ms(audio)
                return None if onset is None else s_ms + onset
        return None

    def segment(self, start_ms: float, end_ms: float) -> np.ndarray:
        a, b = max(0, int(start_ms // FRAME_MS)), int(end_ms // FRAME_MS)
        return np.concatenate(self.recording[a:b]) if b > a else np.zeros(0, np.float32)


class CallSimulator:
    def __init__(
        self,
        conversation: Callable[[CallScript], Conversation],
        stt: SpeechToText,
        tts: TextToSpeech,
        first_chunk_words: int = 8,
        silence_timeout_ms: float = SILENCE_TIMEOUT_MS,
        timer: Callable[[], float] = time.perf_counter,
        max_call_ms: float = MAX_CALL_MS,
    ) -> None:
        self.make_conversation = conversation
        self.stt = stt
        self.tts = tts
        self.first_chunk_words = first_chunk_words
        self.silence_timeout_ms = silence_timeout_ms
        self.timer = timer
        self.max_call_ms = max_call_ms

    # --- the call ---------------------------------------------------------------------------------------------------

    def run(self, call: CallScript) -> CallResult:
        self.line = Line(call.noise)
        self.det = TurnDetector()
        self.speech_start: Event | None = None
        self.speculation: Event | None = None
        self._consumed = 0  # next scripted caller turn not yet put on the line
        conv = self.make_conversation(call)
        records: list[TurnRecord] = []

        hello = TurnRecord(0, None, "greeting", route="greeting", layer="opening_line")
        # The opening 911 line is its own first sentence, so it plays (and is recorded) before the welcome.
        opening = Turn(
            Route(Kind.GREETING, call.property),
            iter([Spoken(text, 0.0, "fixed") for text in greeting_pieces(call.property)]),
        )
        now = self._play(opening, 0.0, hello, call)
        records.append(hello)
        silences, ended_by = 0, ""
        while not ended_by:
            if now >= self.max_call_ms:
                # A guard, not a feature: under babble the first detector kept hearing "speech" and the call never
                # ended. A real deployment would hand the call to a person here.
                ended_by = "max_duration"
                break
            i = self._consumed
            if self.speech_start is None:
                if i >= len(call.turns):
                    ended_by = "script_end"
                    break
                turn = call.turns[i]
                self._consumed = i + 1
                if turn.kind == "silence":
                    if self._advance(now + self.silence_timeout_ms, stop="speech_start") is None:
                        now = self.det.t_ms
                        silences += 1
                        text, end = conv.silence_prompt(silences)
                        rec = TurnRecord(len(records), i, "silence", route="silence", layer="silence_prompt")
                        now = self._play(_fixed_turn(text, Kind.UNCLEAR, call.property), now, rec, call)
                        records.append(rec)
                        ended_by = "silence" if end else ""
                        continue
                else:
                    if turn.audio is None:
                        raise ValueError(f"{call.call_id} turn {i}: a spoken turn needs audio")
                    # A barge-in turn lands here only if the receptionist stopped before its offset.
                    self.line.schedule(now + turn.gap_ms, turn.audio, i)
                    limit = now + turn.gap_ms + len(turn.audio) / 16 + 2_000
                    if self._advance(limit, stop="speech_start") is None:
                        now = self.det.t_ms  # the detector never heard this turn
                        records.append(TurnRecord(len(records), i, "missed", route="not_detected"))
                        # To the receptionist that was silence: it waits, then prompts, as for a silent caller.
                        # (Before decision 21 the simulator went straight to the next scripted turn, so a caller
                        # the detector missed at the end of a call heard nothing at all: emergency-002 dev, U01.)
                        if self._advance(now + self.silence_timeout_ms, stop="speech_start") is None:
                            now = self.det.t_ms
                            silences += 1
                            text, end = conv.silence_prompt(silences)
                            rec = TurnRecord(len(records), i, "silence", route="silence", layer="silence_prompt")
                            now = self._play(_fixed_turn(text, Kind.UNCLEAR, call.property), now, rec, call)
                            records.append(rec)
                            ended_by = "silence" if end else ""
                        continue
            silences = 0
            rec, now, end = self._caller_utterance(conv, call, records, self.speech_start)
            records.append(rec)
            ended_by = "goodbye" if end else ""

        return CallResult(
            call.call_id,
            call.property,
            records,
            list(conv.handoffs),
            list(conv.callback_ids),
            conv.injections,
            ended_by,
            now,
            list(conv.protected),
        )

    # --- pieces -----------------------------------------------------------------------------------------------------

    def _advance(self, until_ms: float, stop: str) -> Event | None:
        """Feed caller-channel frames until ``until_ms`` or the first ``stop`` event."""
        while self.det.t_ms < until_ms:
            for event in self.det.push(self.line.frame(self.det.t_ms)):
                if event.kind == "speech_start":
                    self.speech_start, self.speculation = event, None
                elif event.kind == "speculate":
                    self.speculation = event
                elif event.kind == "resumed":
                    self.speculation = None
                if event.kind == stop:
                    return event
        return None

    def _caller_utterance(
        self, conv: Conversation, call: CallScript, records: list[TurnRecord], start: Event
    ) -> tuple[TurnRecord, float, bool]:
        planned = self.line.planned_at(start.at_ms + FRAME_MS * 2)
        kind = "false_start" if planned is None else call.turns[planned].kind
        rec = TurnRecord(len(records), planned, kind)
        eot = self._advance(start.at_ms + MAX_UTTERANCE_MS, stop="end_of_turn")
        if eot is None:  # forced end after the maximum utterance length
            eot = Event("end_of_turn", self.det.t_ms, self.det.last_voiced_ms)
            self.det.reset()
        spec = self.speculation or eot
        self.speech_start, self.speculation = None, None
        audio = self.line.segment(start.at_ms - PRE_ROLL_MS, spec.at_ms)
        transcript = self.stt.transcribe(audio)
        rec.heard = transcript.text
        rec.last_voiced_ms = eot.last_voiced_ms
        rec.eot_wait_ms = eot.at_ms - (eot.last_voiced_ms or eot.at_ms)
        rec.stt_ms = transcript.compute_ms
        rec.stt_second_pass = transcript.second_pass
        rec.stt_unsure = transcript.unsure
        ready = max(eot.at_ms, spec.at_ms + transcript.compute_ms)
        rec.stt_wait_ms = ready - eot.at_ms

        t0 = self.timer()
        turn = conv.respond(transcript.text, transcript.alternatives, transcript.unsure)
        # The classifier's wait is carried by the piece times (fixed replies at once, quoted answers after the verdict),
        # so it is taken out of the dialog time here rather than counted twice.
        rec.dialog_ms = max(0.0, (self.timer() - t0) * 1000 - turn.classifier_wall_ms)
        if turn.verdict is not None:
            rec.classifier, rec.classifier_reason = turn.verdict.verdict, turn.verdict.reason
            rec.classifier_ms = turn.verdict.ms
            usage = turn.verdict.usage
            rec.classifier_cost_micro_usd = usage.cost_micro_usd if usage is not None else 0
        rec.route = turn.route.kind.value
        rec.injection = turn.route.injection
        rec.fail_safe = turn.fail_safe
        rec.layer, rec.paged, rec.keywords = turn.layer, turn.paged, dict(turn.keywords)
        now = self._play(turn, ready + rec.dialog_ms, rec, call)
        return rec, now, turn.end_call

    def _play(self, turn: Turn, base: float, rec: TurnRecord, call: CallScript) -> float:
        """Synthesize and play the turn's pieces; return the time the receptionist stops talking."""
        next_index = self._consumed
        barge = call.turns[next_index] if next_index < len(call.turns) else None
        tts_free = play_end = base
        first = True
        for piece in turn.pieces():
            ready = base + piece.at_ms
            if piece.source == "model" and rec.model_first_sentence_ms is None:
                rec.model_first_sentence_ms = piece.at_ms
            chunks = speech_chunks(piece.text, self.first_chunk_words) if piece.source == "model" else [piece.text]
            for text in chunks:
                speech = self.tts.synthesize(text)
                audio_ready = max(ready, tts_free) + speech.compute_ms
                tts_free = audio_ready
                play_start = max(audio_ready, play_end)
                chunk = ChunkRecord(
                    text, piece.source, speech.compute_ms, speech.cached, play_start, play_start + speech.duration_ms
                )
                if first:
                    rec.tts_first_ms = speech.compute_ms
                    if rec.last_voiced_ms is not None:
                        rec.ttfw_ms = play_start - rec.last_voiced_ms
                    if barge is not None and barge.kind == "barge_in" and barge.audio is not None:
                        self.line.schedule(play_start + barge.offset_ms, barge.audio, next_index)
                        self._consumed = next_index + 1
                    first = False
                event = self._advance(chunk.play_end_ms, stop="speech_start")
                if event is not None:
                    stop_ms = self.det.t_ms + FRAME_MS  # playback stops at the next frame boundary
                    if stop_ms > chunk.play_start_ms:  # otherwise this chunk never started playing
                        chunk.cut, chunk.play_end_ms = True, min(stop_ms, chunk.play_end_ms)
                        rec.chunks.append(chunk)
                    rec.interrupted = True
                    planned = self.line.planned_at(event.at_ms + FRAME_MS * 2)
                    if planned is None:
                        rec.false_barge_in = True
                    else:
                        onset = self.line.true_onset(planned)
                        rec.barge_in_stop_ms = None if onset is None else stop_ms - onset
                    turn.cancel()
                    self._finish_usage(turn, rec)
                    return stop_ms
                rec.chunks.append(chunk)
                play_end = chunk.play_end_ms
        self._finish_usage(turn, rec)
        return play_end

    @staticmethod
    def _finish_usage(turn: Turn, rec: TurnRecord) -> None:
        usage = turn.usage
        if usage is not None:
            rec.model_cost_micro_usd = usage.cost_micro_usd
            rec.model_tokens = (usage.input_tokens, usage.output_tokens)
            rec.model_cancelled = usage.cancelled
        rec.blocked = list(turn.blocked)
        rec.citations = list(turn.citations)


def _fixed_turn(text: str, kind: Kind, prop: str) -> Turn:
    return Turn(Route(kind, prop), iter([Spoken(text, 0.0, "fixed")]))


def write_log(result: CallResult, directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{result.call_id}.json"
    path.write_text(json.dumps(result.log_record(), indent=1), encoding="utf-8", newline="\n")
    return path
