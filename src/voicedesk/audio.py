"""Audio frames, voice detection and end-of-turn detection.

Everything runs on 16 kHz mono float32 audio in 20 ms frames (320 samples), the shape a phone adapter would deliver
after decoding. The voice detector is our own (decision 4): frame energy against an adaptive noise floor, with a
short run of voiced frames needed to start speech so a click or a cough does not count.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterator
from dataclasses import dataclass, field

import numpy as np

SAMPLE_RATE = 16_000
FRAME_MS = 20
FRAME = SAMPLE_RATE * FRAME_MS // 1000  # 320 samples
EOT_SILENCE_MS = 700  # pre-registered end-of-turn wait
SPECULATE_MS = 300  # start transcribing after this much silence; discarded if the caller goes on


def frames(samples: np.ndarray) -> Iterator[np.ndarray]:
    """Split audio into whole 20 ms frames; a short tail is padded with zeros."""
    samples = np.asarray(samples, dtype=np.float32)
    for start in range(0, len(samples), FRAME):
        frame = samples[start : start + FRAME]
        if len(frame) < FRAME:
            frame = np.pad(frame, (0, FRAME - len(frame)))
        yield frame


def rms_db(frame: np.ndarray) -> float:
    rms = float(np.sqrt(np.mean(np.square(frame, dtype=np.float64))))
    return 20.0 * np.log10(max(rms, 1e-6))


def resample(samples: np.ndarray, rate_from: int, rate_to: int) -> np.ndarray:
    """Linear-interpolation resampling. Good enough for speech at these rates; no extra dependency."""
    samples = np.asarray(samples, dtype=np.float32)
    if rate_from == rate_to or len(samples) == 0:
        return samples
    n_out = round(len(samples) * rate_to / rate_from)
    x_out = np.arange(n_out) * (rate_from / rate_to)
    return np.interp(x_out, np.arange(len(samples)), samples).astype(np.float32)


def phone_band(samples: np.ndarray, rate: int = SAMPLE_RATE) -> np.ndarray:
    """Approximate a phone line: 300-3,400 Hz band, through 8 kHz and back."""
    narrow = resample(samples, rate, 8_000)
    spectrum = np.fft.rfft(narrow)
    freqs = np.fft.rfftfreq(len(narrow), 1 / 8_000)
    spectrum[(freqs < 300) | (freqs > 3_400)] = 0
    return resample(np.fft.irfft(spectrum, len(narrow)).astype(np.float32), 8_000, rate)


@dataclass
class EnergyVAD:
    """Voiced if a frame is ``margin_db`` above the noise floor and above an absolute minimum.

    The floor is the 30th percentile of frame levels over the last 8 seconds. Version 1 tracked a running minimum;
    on the dev calls with babble noise it reported about 9 false speech starts a minute (the floor dropped in the
    babble's quiet moments, then the next word looked like a caller). A percentile over a long window sits inside
    fluctuating noise. Voiced frames enter the window at a quarter rate (``voiced_keep``): with every frame kept, an
    11-second sentence filled the window, raised the floor and was split into five turns under noise. A real step up
    in noise is still absorbed, in about 20 seconds.
    """

    margin_db: float = 12.0
    hold_margin_db: float = 6.0
    spread_pad_db: float = 3.0
    min_db: float = -48.0
    percentile: float = 30.0
    window_frames: int = 400
    voiced_keep: int = 4
    levels: deque[float] = field(default_factory=deque)
    noise_levels: deque[float] = field(default_factory=deque)
    voiced_seen: int = 0
    hold_frames: int = 50
    since_voiced: int = 10**9

    def is_voiced(self, frame: np.ndarray) -> bool:
        level = rms_db(frame)
        floor = float(np.percentile(self.levels, self.percentile)) if len(self.levels) >= 10 else level
        margin = self.margin_db
        if self.since_voiced < self.hold_frames:
            # Inside speech: stay voiced on quieter syllables, but never closer to the floor than the noise's own
            # spread (measured on unvoiced frames only), so babble cannot hold the turn open.
            spread = 0.0
            if len(self.noise_levels) >= 10:
                low, high = np.percentile(self.noise_levels, [self.percentile, 90])
                spread = float(high - low)
            margin = min(self.margin_db, max(self.hold_margin_db, spread + self.spread_pad_db))
        voiced = level > max(floor + margin, self.min_db)
        self.since_voiced = 0 if voiced else self.since_voiced + 1
        if self.since_voiced >= self.hold_frames:  # a second clear of speech: only the line's own noise
            self.noise_levels.append(level)
            if len(self.noise_levels) > self.window_frames:
                self.noise_levels.popleft()
        if voiced:
            self.voiced_seen += 1
        if not voiced or self.voiced_seen % self.voiced_keep == 0:
            self.levels.append(level)
            if len(self.levels) > self.window_frames:
                self.levels.popleft()
        return voiced


@dataclass
class Event:
    kind: str  # speech_start | speculate | resumed | end_of_turn
    at_ms: float  # frame-accurate time of the event's evidence
    last_voiced_ms: float | None = None  # end of the last voiced frame (for speculate / end_of_turn)


@dataclass
class TurnDetector:
    """Turns a stream of frames into speech start, speculative-transcription and end-of-turn events.

    ``speech_start`` is reported at the first of ``start_frames`` voiced frames in a row (its true onset), when the
    last of them arrives. ``end_of_turn`` fires after ``eot_ms`` of silence; ``speculate`` after ``speculate_ms``.
    """

    vad: EnergyVAD = field(default_factory=EnergyVAD)
    start_frames: int = 3
    eot_ms: int = EOT_SILENCE_MS
    speculate_ms: int = SPECULATE_MS
    t_ms: float = 0.0
    in_speech: bool = False
    run: int = 0
    silence_ms: float = 0.0
    last_voiced_ms: float | None = None
    speculated: bool = False

    def reset(self) -> None:
        self.in_speech, self.run, self.silence_ms, self.last_voiced_ms, self.speculated = False, 0, 0.0, None, False

    def push(self, frame: np.ndarray) -> list[Event]:
        events: list[Event] = []
        start = self.t_ms
        self.t_ms += FRAME_MS
        voiced = self.vad.is_voiced(frame)
        if not self.in_speech:
            self.run = self.run + 1 if voiced else 0
            if self.run >= self.start_frames:
                self.in_speech = True
                self.silence_ms = 0.0
                self.last_voiced_ms = self.t_ms
                events.append(Event("speech_start", start - (self.start_frames - 1) * FRAME_MS))
            return events
        if voiced:
            if self.speculated:
                events.append(Event("resumed", start))
            self.speculated = False
            self.silence_ms = 0.0
            self.last_voiced_ms = self.t_ms
            return events
        self.silence_ms += FRAME_MS
        if not self.speculated and self.silence_ms >= self.speculate_ms:
            self.speculated = True
            events.append(Event("speculate", self.t_ms, self.last_voiced_ms))
        if self.silence_ms >= self.eot_ms:
            events.append(Event("end_of_turn", self.t_ms, self.last_voiced_ms))
            self.in_speech, self.run, self.speculated = False, 0, False
            self.silence_ms = 0.0
        return events


def speech_onset_ms(samples: np.ndarray, threshold_db: float = -40.0) -> float | None:
    """Ground truth for tests and the eval: start of the first frame of clean audio above ``threshold_db``."""
    for i, frame in enumerate(frames(samples)):
        if rms_db(frame) > threshold_db:
            return float(i * FRAME_MS)
    return None
