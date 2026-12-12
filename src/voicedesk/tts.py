"""Text-to-speech behind a small interface: Kokoro-82M locally (Apache 2.0 weights, MIT runtime), scripted for tests.

Fixed replies (greeting, callback offer, emergency line) are the same every time, so they are synthesized once at
start-up and served from a cache. Model sentences are synthesized as they arrive, with a long first sentence split
at its first comma so the first audio is ready sooner.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

import numpy as np

from voicedesk.audio import SAMPLE_RATE, resample

ROOT = Path(__file__).resolve().parents[2]
MODEL_DIR = ROOT / "models"
DEFAULT_VOICE = "af_heart"
KOKORO_RATE = 24_000


@dataclass
class Speech:
    samples: np.ndarray  # 16 kHz float32
    compute_ms: float
    cached: bool = False

    @property
    def duration_ms(self) -> float:
        return len(self.samples) * 1000 / SAMPLE_RATE


class TextToSpeech(Protocol):
    name: str

    def synthesize(self, text: str) -> Speech: ...


JOINERS = {"and", "but", "or", "with", "for", "from", "until", "unless", "if", "when", "because", "including",
           "except", "so", "which", "who", "while"}  # fmt: skip


def speech_chunks(text: str, first_max_words: int = 8) -> list[str]:
    """Split a long sentence once so the first chunk has at most ``first_max_words`` words.

    Text-to-speech time grows with the audio length, so the first chunk decides how soon the caller hears anything.
    Split at a comma if there is one early enough, else before a joining word ("and", "with", "until"...), else
    after ``first_max_words`` words. Sentences up to ``first_max_words + 3`` words stay whole.
    """
    words = text.split()
    if first_max_words <= 0 or len(words) <= first_max_words + 3:
        return [text]
    for i, word in enumerate(words[:first_max_words]):
        if word.endswith(",") and i >= 2:
            return [" ".join(words[: i + 1]), " ".join(words[i + 1 :])]
    for i in range(first_max_words, 2, -1):
        if words[i].lower().strip(",.") in JOINERS:
            return [" ".join(words[:i]), " ".join(words[i:])]
    return [" ".join(words[:first_max_words]), " ".join(words[first_max_words:])]


MONEY = re.compile(r"\$(\d[\d,]*)(?:\.(\d{2}))?")
CLOCK = re.compile(r"\b(\d{1,2}):(\d{2})\b")
EMERGENCY_NUMBER = re.compile(r"\b911\b")


def _clock(m: re.Match[str]) -> str:
    hour, minute = m.group(1), m.group(2)
    if minute == "00":
        return hour
    return f"{hour} oh {minute[1]}" if minute.startswith("0") else f"{hour} {minute}"


def speakable(text: str) -> str:
    """Fixes before synthesis so the phonemizer says what a person would: "11:00" was read as "eleven zero zero"
    and "911" as "nine hundred eleven". Only the audio changes; logs keep the original text."""
    text = MONEY.sub(lambda m: f"{m.group(1)} dollars" + (f" {m.group(2)} cents" if m.group(2) else ""), text)
    text = CLOCK.sub(_clock, text)
    text = EMERGENCY_NUMBER.sub("nine one one", text)
    return text.replace("&", " and ").replace("/", " or ")


@dataclass
class CachingTTS:
    """Wraps an engine; texts given to ``precache`` are returned instantly afterwards."""

    engine: Callable[[str], np.ndarray]
    name: str = "engine"
    cache: dict[str, np.ndarray] = field(default_factory=dict)

    def precache(self, texts: Iterable[str]) -> None:
        for text in texts:
            if text not in self.cache:
                self.cache[text] = self.engine(speakable(text))

    def synthesize(self, text: str) -> Speech:
        if text in self.cache:
            return Speech(self.cache[text], 0.0, cached=True)
        start = time.perf_counter()
        samples = self.engine(speakable(text))
        return Speech(samples, (time.perf_counter() - start) * 1000)


def kokoro_tts(
    voice: str = DEFAULT_VOICE, speed: float = 1.0, threads: int = 4, model_dir: Path = MODEL_DIR
) -> CachingTTS:  # pragma: no cover - needs the speech extras and local model files
    import onnxruntime as ort
    from kokoro_onnx import Kokoro

    options = ort.SessionOptions()
    options.intra_op_num_threads = threads
    session = ort.InferenceSession(
        str(model_dir / "kokoro-v1.0.onnx"), sess_options=options, providers=["CPUExecutionProvider"]
    )
    kokoro = Kokoro.from_session(session, str(model_dir / "voices-v1.0.bin"))

    def engine(text: str) -> np.ndarray:
        samples, rate = kokoro.create(text, voice=voice, speed=speed, lang="en-us")
        return resample(samples, rate, SAMPLE_RATE)

    tts = CachingTTS(engine, name=f"kokoro-82m/{voice}")
    engine("Hello.")  # warm-up: the first call loads the phonemizer
    return tts


def scripted_engine(ms_per_word: float = 300.0) -> Callable[[str], np.ndarray]:
    """A quiet tone whose length follows the word count. For tests and timing simulations."""

    def engine(text: str) -> np.ndarray:
        n = int(SAMPLE_RATE * ms_per_word * max(1, len(text.split())) / 1000)
        t = np.arange(n) / SAMPLE_RATE
        return (0.1 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)

    return engine


@dataclass
class ScriptedTTS:
    """Synthesizes a tone with a simulated compute time: ``base_ms + rtf × audio length``; cached texts cost 0."""

    base_ms: float = 300.0
    rtf: float = 0.3
    ms_per_word: float = 300.0
    name: str = "scripted"
    cached_texts: set[str] = field(default_factory=set)

    def __post_init__(self) -> None:
        self._engine = scripted_engine(self.ms_per_word)

    def precache(self, texts: Iterable[str]) -> None:
        self.cached_texts.update(texts)

    def synthesize(self, text: str) -> Speech:
        samples = self._engine(text)
        if text in self.cached_texts:
            return Speech(samples, 0.0, cached=True)
        return Speech(samples, self.base_ms + self.rtf * len(samples) * 1000 / SAMPLE_RATE)


def fixed_texts(dialog_module: Any, properties: Iterable[str]) -> list[str]:
    """Every fixed reply the dialog can say, for ``precache``."""
    texts = [v for k, v in vars(dialog_module).items() if k.isupper() and isinstance(v, str)]
    texts += list(dialog_module.FIXED.values())
    texts += [dialog_module.greeting(p) for p in properties]
    texts += [piece for p in properties for piece in dialog_module.greeting_pieces(p)]
    texts.append("Would you like that?")
    return sorted(set(texts))
