"""Run a few calls through the real local speech stack (faster-whisper + Kokoro) with the offline answerer.

No model API, no network (Hugging Face cache only). Prints what was heard and said, and the per-turn timings.
Timings are PROVISIONAL: other sessions share this laptop.

    python scripts/speech_smoke.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("HF_HUB_OFFLINE", "1")

from voicedesk import dialog  # noqa: E402
from voicedesk.callbacks import CallbackQueue  # noqa: E402
from voicedesk.callsim import CallerTurn, CallScript, CallSimulator  # noqa: E402
from voicedesk.dialog import Conversation  # noqa: E402
from voicedesk.extractive import extractive_answer  # noqa: E402
from voicedesk.gateway_client import ScriptedModelClient  # noqa: E402
from voicedesk.knowledge import PROPERTIES, Knowledge  # noqa: E402
from voicedesk.router import maybe_emergency  # noqa: E402
from voicedesk.stt import RETRY_STT_MODEL, WhisperSTT  # noqa: E402
from voicedesk.tts import fixed_texts, kokoro_tts  # noqa: E402

LINES = [
    ("beach-resort", "am_michael", ["What time is check-out?", "Can I bring my dog?", "Thanks, goodbye."]),
    (
        "mountain-lodge",
        "bf_emma",
        [
            "Please cancel my booking for tonight.",
            "Yes please.",
            "My name is Alex Moreno, five five five, zero one two three.",
        ],
    ),
]


def main() -> int:
    knowledge = Knowledge()
    receptionist = kokoro_tts()
    receptionist.precache(fixed_texts(dialog, PROPERTIES))
    stt = WhisperSTT(second_pass=RETRY_STT_MODEL, recheck=maybe_emergency)

    def make(call: CallScript) -> Conversation:
        model = ScriptedModelClient(extractive_answer)
        return Conversation(call.property, model, knowledge, CallbackQueue(), call_id=call.call_id)

    sim = CallSimulator(make, stt, receptionist)
    for prop, voice, texts in LINES:
        caller = kokoro_tts(voice=voice)
        turns = [CallerTurn("reply", caller.engine(t), t) for t in texts]
        result = sim.run(CallScript(f"smoke-{prop}", prop, turns))
        print(f"\n== {prop} (caller voice {voice}) ended_by={result.ended_by}")
        for t in result.turns:
            timing = ""
            if t.ttfw_ms is not None:
                timing = (
                    f" | eot {t.eot_wait_ms:.0f} stt {t.stt_ms:.0f} (wait {t.stt_wait_ms:.0f}) dialog "
                    f"{t.dialog_ms:.0f} model1st {t.model_first_sentence_ms or 0:.0f} tts1st "
                    f"{t.tts_first_ms:.0f} -> TTFW {t.ttfw_ms:.0f} ms"
                )
            print(f"[{t.caller_kind}] heard={t.heard!r} route={t.route}{timing}")
            print(f"    said: {t.said}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
