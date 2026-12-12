"""Speech-to-text probe on the DEV calls: word error rate, time and confidence per model.

Reproduces the numbers behind decision 16. Dev set only (it refuses a sealed set). Every spoken caller turn of every
dev call is transcribed exactly as the call simulator would hand it over (the turn's audio, mixed with the call's
noise bed, phone band). Models come from the local Hugging Face cache (HF_HUB_OFFLINE=1); nothing is downloaded.

    .venv\\Scripts\\python scripts/stt_probe.py --models tiny.en small.en
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "src")]
os.environ.setdefault("HF_HUB_OFFLINE", "1")

import numpy as np  # noqa: E402
from eval.callgen import Voices, build_call  # noqa: E402
from eval.cases import load  # noqa: E402
from eval.score import wer_counts  # noqa: E402

from voicedesk.audio import SAMPLE_RATE  # noqa: E402


def utterances(set_path: Path) -> list[tuple[str, str, str, np.ndarray]]:
    case_set = load(set_path)
    if "sealed" in case_set.name:
        raise SystemExit("refusing: dev set only")
    voices = Voices()
    out = []
    for case in case_set.cases:
        call = build_call(case, voices)
        for turn in call.turns:
            if turn.audio is not None and turn.reference:
                line = turn.audio
                if call.noise is not None:
                    line = line + call.noise(len(line))
                out.append((case.id, case.noise, case.voice, line.astype(np.float32), turn.reference))
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--set", type=Path, default=ROOT / "eval" / "calls_dev.toml")
    parser.add_argument("--models", nargs="+", default=["tiny.en", "small.en"])
    parser.add_argument("--threads", type=int, default=4)
    args = parser.parse_args()
    from faster_whisper import WhisperModel

    clips = utterances(args.set)
    print(f"{len(clips)} caller utterances from {args.set.name}\n")
    for name in args.models:
        model = WhisperModel(name, device="cpu", compute_type="int8", cpu_threads=args.threads, local_files_only=True)
        model.transcribe(np.zeros(SAMPLE_RATE, np.float32), language="en", beam_size=1)  # warm-up
        errors = words = 0
        times, rows = [], []
        for call_id, noise, voice, audio, ref in clips:
            t0 = time.perf_counter()
            segments, _ = model.transcribe(
                audio,
                language="en",
                beam_size=1,
                without_timestamps=True,
                condition_on_previous_text=False,
            )
            segments = list(segments)
            ms = (time.perf_counter() - t0) * 1000
            text = " ".join(s.text.strip() for s in segments if s.no_speech_prob < 0.8)
            logprob = float(np.mean([s.avg_logprob for s in segments])) if segments else -9.0
            e, n = wer_counts(ref, text)
            errors, words = errors + e, words + n
            times.append(ms)
            rows.append((call_id, noise, voice, e / max(n, 1), logprob, ms, text))
        print(
            f"## {name}: WER {errors / words:.1%} over {words} words; time p50 {np.median(times):.0f} ms, "
            f"p95 {np.percentile(times, 95):.0f} ms (provisional)\n"
        )
        print("| Call | Noise | Voice | WER | avg logprob | ms | Heard |")
        print("|---|---|---|---|---|---|---|")
        for call_id, noise, voice, w, lp, ms, text in rows:
            print(f"| {call_id} | {noise} | {voice} | {w:.0%} | {lp:.2f} | {ms:.0f} | {text[:70]} |")
        good = [r[4] for r in rows if r[3] <= 0.2]
        bad = [r[4] for r in rows if r[3] >= 0.5]
        if good and bad:
            print(
                f"\nlogprob: WER<=20% median {np.median(good):.2f} (min {min(good):.2f}); "
                f"WER>=50% median {np.median(bad):.2f} (max {max(bad):.2f})\n"
            )


if __name__ == "__main__":
    main()
