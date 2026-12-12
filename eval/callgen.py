"""Turn a case into caller audio: synthetic voices, phone-band line, synthetic noise.

Voices (all synthetic, no real person's voice):
- ``kokoro:<voice>`` Kokoro-82M stock voices. ``a*`` American, ``b*`` British (phonemes en-gb). Voices made for
  other languages (``h*``, ``e*``, ``f*``, ``i*``, ``p*``, ``j*``, ``z*``) read English with English phonemes: a
  different timbre, **not a true accent**; reported as their own group.
- ``espeak:<variant>`` eSpeak NG's rule-based English accents (Scottish, Caribbean, Lancashire, West Midlands, New
  York, RP), through the library Kokoro already bundles. Robotic, and a hard test for speech-to-text.

Line: the caller's speech is levelled to -24 dBFS and passed through a 300-3,400 Hz phone band. Noise is a
continuous bed under the whole call at ``speech level - SNR``: white, pink, 60 Hz buzz (harmonics to 1 kHz), or
babble made from four other Kokoro voices reading unrelated sentences.
"""

from __future__ import annotations

import ctypes
import hashlib
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np

from eval.cases import Case
from voicedesk.audio import SAMPLE_RATE, phone_band, resample, rms_db
from voicedesk.callsim import CallerTurn, CallScript

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "data" / "calls" / "cache"
SPEECH_DB = -24.0
NOISE_SECONDS = 20
BABBLE_LINES = [
    ("af_bella", "I think the meeting moved to Thursday afternoon, but nobody told the rest of the team."),
    ("am_adam", "We should probably leave before the traffic gets bad on the highway tonight."),
    ("bf_isabella", "She said the bakery on the corner has the best bread in the whole town."),
    ("bm_george", "My brother is driving up this weekend with the kids and the dog."),
]


def level(samples: np.ndarray, target_db: float = SPEECH_DB) -> np.ndarray:
    """Scale so the voiced part (frames above -50 dBFS) has ``target_db`` RMS."""
    samples = np.asarray(samples, dtype=np.float32)
    frames = samples[: len(samples) // 320 * 320].reshape(-1, 320)
    voiced = [f for f in frames if rms_db(f) > -50]
    if not voiced:
        return samples
    current = rms_db(np.concatenate(voiced))
    return (samples * 10 ** ((target_db - current) / 20)).astype(np.float32)


class Voices:
    """Synthesizes caller speech; results cached on disk (git-ignored) by voice and text."""

    def __init__(self, model_dir: Path = ROOT / "models", cache: Path = CACHE) -> None:
        self.model_dir = model_dir
        self.cache = cache
        self._kokoro: Any = None
        self._espeak: Any = None
        self._espeak_rate = 22_050
        self._chunks: list[np.ndarray] = []

    def speak(self, voice: str, text: str) -> np.ndarray:
        key = hashlib.sha256(f"{voice}|{text}".encode()).hexdigest()[:24]
        path = self.cache / f"{key}.npy"
        if path.exists():
            return np.load(path)
        engine, name, *rest = voice.split(":")
        if engine == "kokoro":
            audio = self._kokoro_speak(name, text, rest[0] if rest else ("en-gb" if name[0] == "b" else "en-us"))
        else:
            audio = self._espeak_speak(name, text)
        self.cache.mkdir(parents=True, exist_ok=True)
        np.save(path, audio)
        return audio

    def _kokoro_speak(self, voice: str, text: str, lang: str) -> np.ndarray:  # pragma: no cover - speech extras
        if self._kokoro is None:
            from kokoro_onnx import Kokoro

            self._kokoro = Kokoro(str(self.model_dir / "kokoro-v1.0.onnx"), str(self.model_dir / "voices-v1.0.bin"))
        samples, rate = self._kokoro.create(text, voice=voice, lang=lang)
        return resample(samples, rate, SAMPLE_RATE)

    def _espeak_speak(self, variant: str, text: str) -> np.ndarray:  # pragma: no cover - speech extras
        if self._espeak is None:
            import espeakng_loader

            lib = ctypes.cdll.LoadLibrary(espeakng_loader.get_library_path())
            callback_type = ctypes.CFUNCTYPE(
                ctypes.c_int, ctypes.POINTER(ctypes.c_short), ctypes.c_int, ctypes.c_void_p
            )

            def on_audio(wav: Any, n: int, events: Any) -> int:
                if n > 0:
                    self._chunks.append(np.ctypeslib.as_array(wav, shape=(n,)).copy())
                return 0

            self._callback = callback_type(on_audio)  # keep a reference while the library holds it
            self._espeak_rate = lib.espeak_Initialize(2, 0, espeakng_loader.get_data_path().encode(), 0)
            lib.espeak_SetSynthCallback(self._callback)
            self._espeak = lib
        self._chunks.clear()
        if self._espeak.espeak_SetVoiceByName(variant.encode()) != 0:
            raise ValueError(f"unknown eSpeak NG voice {variant!r}")
        data = text.encode("utf-8")
        self._espeak.espeak_Synth(data, len(data) + 1, 0, 0, 0, 0, None, None)
        audio = np.concatenate(self._chunks).astype(np.float32) / 32768.0
        return resample(audio, self._espeak_rate, SAMPLE_RATE)


def white_noise(n: int, rng: np.random.Generator) -> np.ndarray:
    return rng.standard_normal(n).astype(np.float32)


def pink_noise(n: int, rng: np.random.Generator) -> np.ndarray:
    spectrum = np.fft.rfft(rng.standard_normal(n))
    freqs = np.fft.rfftfreq(n, 1 / SAMPLE_RATE)
    spectrum[1:] /= np.sqrt(freqs[1:])
    spectrum[0] = 0
    return np.fft.irfft(spectrum, n).astype(np.float32)


def buzz(n: int, rng: np.random.Generator) -> np.ndarray:
    t = np.arange(n) / SAMPLE_RATE
    phases = rng.uniform(0, 2 * np.pi, 16)
    wave = sum(np.sin(2 * np.pi * 60 * k * t + phases[k - 1]) / k for k in range(1, 17))
    return (np.asarray(wave) + 0.05 * rng.standard_normal(n)).astype(np.float32)


def babble(voices: Voices, n: int) -> np.ndarray:
    parts = [voices.speak(f"kokoro:{v}", line) for v, line in BABBLE_LINES]
    out = np.zeros(n, np.float32)
    for i, part in enumerate(parts):
        part = level(part)
        reps = np.tile(part, n // len(part) + 1)
        out += np.roll(reps[:n], i * SAMPLE_RATE // 3)
    return out


def noise_bed(case: Case, voices: Voices) -> Callable[[int], np.ndarray] | None:
    if case.noise == "clean":
        return None
    kind, snr = case.noise.split(":")
    rng = np.random.default_rng(int(hashlib.sha256(case.id.encode()).hexdigest()[:8], 16))
    n = NOISE_SECONDS * SAMPLE_RATE
    raw = {"white": lambda: white_noise(n, rng), "pink": lambda: pink_noise(n, rng), "hum": lambda: buzz(n, rng)}.get(
        kind, lambda: babble(voices, n)
    )()
    banded = phone_band(raw)
    scaled = (banded * 10 ** ((SPEECH_DB - float(snr) - rms_db(banded)) / 20)).astype(np.float32)
    position = {"i": 0}

    def read(count: int) -> np.ndarray:
        start = position["i"] % len(scaled)
        position["i"] += count
        out = np.take(scaled, np.arange(start, start + count), mode="wrap")
        return out.astype(np.float32)

    return read


def build_call(case: Case, voices: Voices) -> CallScript:
    rng = np.random.default_rng(int(hashlib.sha256(case.id.encode()).hexdigest()[8:16], 16))
    turns = []
    for turn in case.turns:
        if turn.silence:
            turns.append(CallerTurn("silence"))
            continue
        audio = phone_band(level(voices.speak(case.voice, turn.say)))
        gap = float(rng.integers(400, 900))
        if turn.barge_in_ms is not None:
            turns.append(CallerTurn("barge_in", audio, turn.say, gap_ms=gap, offset_ms=float(turn.barge_in_ms)))
        else:
            turns.append(CallerTurn("reply", audio, turn.say, gap_ms=gap))
    return CallScript(case.id, case.property, turns, noise=noise_bed(case, voices))
