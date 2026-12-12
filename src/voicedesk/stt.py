"""Speech-to-text behind a small interface: faster-whisper locally (MIT), a scripted one for tests."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

import numpy as np

DEFAULT_STT_MODEL = "tiny.en"
RETRY_STT_MODEL = "small.en"
# Below this mean segment log-probability a tiny.en transcript is re-done with small.en (decision 16). On the dev
# calls every tiny.en transcript with a word error rate of 20% or less scored -0.37 or higher; the median garbled one
# (50% or more) scored -0.84.
MIN_CONFIDENCE = -0.5
NO_SEGMENTS = -9.0
MAX_TOKENS = 128


@dataclass
class Transcript:
    text: str
    compute_ms: float
    confidence: float = 0.0  # mean avg_logprob of the kept segments (0 when the engine doesn't say)
    model: str = ""
    second_pass: bool = False
    # Decision 20: the other pass's text (tiny.en's, when small.en re-did the turn), so the router can check both for
    # an emergency; and whether the final text is still below ``MIN_CONFIDENCE``.
    alternatives: tuple[str, ...] = ()
    unsure: bool = False


class SpeechToText(Protocol):
    name: str

    def transcribe(self, samples: np.ndarray) -> Transcript: ...


class WhisperSTT:
    """faster-whisper on the CPU, int8, greedy, English. Loads from the local model cache only.

    ``tiny.en`` answers first (about 0.46 s per dev utterance, provisional). When it is unsure (``MIN_CONFIDENCE``) and
    a ``second_pass`` model is set, the same audio is transcribed again with it: ``small.en`` halves the word error
    rate on the dev calls (50% to 23%) but takes about 4 s here, so it runs only when needed (decision 16).
    """

    def __init__(
        self,
        model: str = DEFAULT_STT_MODEL,
        threads: int = 4,
        loader: Callable[..., Any] | None = None,
        second_pass: str | None = None,
        min_confidence: float = MIN_CONFIDENCE,
        recheck: Callable[[str], bool] | None = None,
    ):
        """``recheck``: first-pass text that must get the second pass however confident tiny.en is. The runners pass
        ``router.maybe_emergency``: dev call D17's garbled emergency ("one collapse in the lobby") scored as sure."""
        if loader is None:  # pragma: no cover - needs the speech extras
            from faster_whisper import WhisperModel

            loader = WhisperModel
        self.model = model
        self.name = f"faster-whisper/{model}" + (f"+{second_pass}" if second_pass else "")
        self._model = loader(model, device="cpu", compute_type="int8", cpu_threads=threads, local_files_only=True)
        self._second = None
        self.second_model = second_pass
        if second_pass:
            self._second = loader(
                second_pass, device="cpu", compute_type="int8", cpu_threads=threads, local_files_only=True
            )
        self.min_confidence = min_confidence
        self.recheck = recheck

    @staticmethod
    def _run(model: Any, samples: np.ndarray) -> tuple[str, float]:
        # Greedy at temperature 0 only, with a token cap: Whisper's default temperature fallback re-decoded a
        # repeating digit string six times and took 38 s on dev call D14. A phone turn never needs 128 tokens.
        segments, _ = model.transcribe(
            samples,
            language="en",
            beam_size=1,
            temperature=0.0,
            max_new_tokens=MAX_TOKENS,
            vad_filter=False,
            without_timestamps=True,
            condition_on_previous_text=False,
        )
        kept = [s for s in segments if s.no_speech_prob < 0.8]
        text = " ".join(s.text.strip() for s in kept).strip()
        confidence = float(np.mean([s.avg_logprob for s in kept])) if kept else NO_SEGMENTS
        return text, confidence

    def transcribe(self, samples: np.ndarray) -> Transcript:
        start = time.perf_counter()
        audio = np.asarray(samples, dtype=np.float32)
        text, confidence = self._run(self._model, audio)
        must_check = self.recheck is not None and self.recheck(text)
        if self._second is None or (confidence >= self.min_confidence and not must_check):
            unsure = confidence < self.min_confidence
            return Transcript(text, (time.perf_counter() - start) * 1000, confidence, self.model, unsure=unsure)
        first = text
        text, confidence = self._run(self._second, audio)
        return Transcript(
            text,
            (time.perf_counter() - start) * 1000,
            confidence,
            str(self.second_model),
            True,
            alternatives=(first,) if first and first != text else (),
            unsure=confidence < self.min_confidence,
        )


class ScriptedSTT:
    """Returns prepared transcripts in order, with a fixed simulated compute time."""

    name = "scripted"

    def __init__(self, texts: list[str | Transcript], compute_ms: float = 300.0) -> None:
        """Each item is a text, or a full ``Transcript`` (to script alternatives or low confidence)."""
        self.texts = list(texts)
        self.compute_ms = compute_ms
        self.calls = 0

    def transcribe(self, samples: np.ndarray) -> Transcript:
        self.calls += 1
        item = self.texts.pop(0) if self.texts else ""
        if isinstance(item, Transcript):
            return item
        return Transcript(item, self.compute_ms)
