"""Voice-detector probe: false starts on noise, utterances heard, ended and split, and end-of-turn delay.

Reproduces the numbers behind decision 14. Uses only dev-set noise types and its own probe sentences (never the sealed
set). Needs the speech extras (Kokoro and eSpeak NG voices come from the on-disk cache in data/calls/cache).

    .venv\\Scripts\\python scripts/vad_probe.py            # current detector
    .venv\\Scripts\\python scripts/vad_probe.py --compare  # also the version-2 rule (no hold margin)
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "src")]

import numpy as np  # noqa: E402
from eval.callgen import Voices, level, noise_bed  # noqa: E402
from eval.cases import load  # noqa: E402

from voicedesk.audio import FRAME, FRAME_MS, EnergyVAD, TurnDetector, phone_band, rms_db  # noqa: E402

TEXTS = [
    "Hi, what time is check-out?",
    "Can I speak to a real person, please?",
    "Um, uh, hmm.",
    "There's smoke coming out of the room next door!",
    "The room next to us has been playing loud music for an hour, and this is the third time I've called, "
    "so I really need someone to come up and deal with it right now please.",
]
CALLERS = ["kokoro:am_michael", "kokoro:bf_emma", "espeak:en-029"]
NOISES = ["clean", "white:10", "pink:10", "hum:10", "babble:10", "babble:15"]


def quiet_line(n: int) -> np.ndarray:
    return (np.random.default_rng(0).standard_normal(n) * 1e-4).astype(np.float32)


def probe(make_vad, noise: str, clips, template) -> str:
    case = template.__class__(**{**template.__dict__, "noise": noise, "id": "probe-" + noise})
    bed = noise_bed(case, VOICES) or quiet_line
    det = TurnDetector(vad=make_vad())
    false_starts = sum(e.kind == "speech_start" for _ in range(3000) for e in det.push(bed(FRAME)))  # 60 s
    heard = ended = split = 0
    delays = []
    for sp, end_ms in clips:
        for _ in range(50):
            det.push(bed(FRAME))
        det.reset()
        starts, last_eot = 0, None
        padded = np.concatenate([sp, np.zeros(16000 * 3, np.float32)])
        padded = np.pad(padded, (0, -len(padded) % FRAME))
        for k, i in enumerate(range(0, len(padded), FRAME)):
            for e in det.push(padded[i : i + FRAME] + bed(FRAME)):
                starts += e.kind == "speech_start"
                if e.kind == "end_of_turn":
                    last_eot = (k + 1) * FRAME_MS
        heard += starts >= 1
        split += starts > 1
        if last_eot is not None:
            ended += 1
            delays.append(last_eot - end_ms)
    n = len(clips)
    return (
        f"| {noise} | {false_starts} | {heard}/{n} | {ended}/{n} | {split} | "
        f"{np.median(delays):.0f} | {max(delays):.0f} |"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--compare", action="store_true", help="also run the version-2 rule (hold margin 12 dB)")
    args = parser.parse_args()
    template = load(ROOT / "eval" / "calls_dev.toml").cases[0]
    clips = []
    for voice in CALLERS:
        for text in TEXTS:
            sp = phone_band(level(VOICES.speak(voice, text)))
            levels = [rms_db(sp[i : i + FRAME]) for i in range(0, len(sp) - FRAME, FRAME)]
            clips.append((sp, max(i for i, v in enumerate(levels) if v > -50) * FRAME_MS + FRAME_MS))
    variants = [("current", EnergyVAD)]
    if args.compare:
        variants.append(("v2: no hold margin", lambda: EnergyVAD(hold_margin_db=12)))
    for label, make in variants:
        print(f"\n### {label}\n")
        print("| Noise | False starts / min | Heard | Ended | Split | EOT after speech end p50 (ms) | max (ms) |")
        print("|---|---|---|---|---|---|---|")
        for noise in NOISES:
            print(probe(make, noise, clips, template))


VOICES = Voices()

if __name__ == "__main__":
    main()
