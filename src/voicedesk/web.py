"""Local demo console (127.0.0.1:8720 only): a test call in the browser, live transcript, staff callback queue.

    python -m voicedesk.web            # offline answerer, local speech; nothing leaves the machine

A caller turn is either push-to-talk from the microphone (16-bit WAV from the browser) or a typed line spoken by a
synthetic caller voice. The reply streams back one piece per line (NDJSON): text, then audio, so the first sentence
plays while later ones are still being made. Not a phone line, not deployed, not public.
"""

from __future__ import annotations

import base64
import io
import json
import time
import uuid
import wave
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, StreamingResponse

from voicedesk.audio import SAMPLE_RATE, resample
from voicedesk.callbacks import ApprovalError, CallbackQueue
from voicedesk.dialog import Conversation, greeting
from voicedesk.knowledge import PROPERTIES, Knowledge
from voicedesk.model import ModelClient
from voicedesk.policy.pii import scrub_text
from voicedesk.stt import SpeechToText
from voicedesk.tts import TextToSpeech, speech_chunks

HOST, PORT = "127.0.0.1", 8720  # s20- prefix rule: port 8720
PAGE = Path(__file__).with_name("web_page.html")
MAX_UPLOAD = 16_000 * 2 * 60  # one minute of 16-bit mono audio


def wav_bytes(samples: np.ndarray, rate: int = SAMPLE_RATE) -> bytes:
    pcm = (np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes()
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return out.getvalue()


def read_wav(data: bytes) -> np.ndarray:
    try:
        with wave.open(io.BytesIO(data), "rb") as w:
            if w.getsampwidth() != 2:
                raise ValueError("16-bit PCM only")
            frames = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float32) / 32768
            if w.getnchannels() > 1:
                frames = frames.reshape(-1, w.getnchannels()).mean(axis=1)
            return resample(frames, w.getframerate(), SAMPLE_RATE)
    except (wave.Error, EOFError) as exc:
        raise ValueError("not a WAV file") from exc


@dataclass
class Demo:
    stt: SpeechToText
    tts: TextToSpeech
    model: ModelClient
    knowledge: Knowledge
    queue: CallbackQueue
    caller_voice: Callable[[str], np.ndarray] | None = None
    calls: dict[str, Conversation] = field(default_factory=dict)

    def start(self, prop: str) -> dict[str, Any]:
        if prop not in PROPERTIES:
            raise HTTPException(400, "unknown property")
        call_id = uuid.uuid4().hex[:10]
        self.calls[call_id] = Conversation(prop, self.model, self.knowledge, self.queue, call_id=call_id)
        text = greeting(prop)
        return {"call_id": call_id, "text": text, "audio": _b64(self.tts.synthesize(text).samples)}

    def conversation(self, call_id: str) -> Conversation:
        """Checked before a response starts streaming (an error can't be sent once it has)."""
        conv = self.calls.get(call_id)
        if conv is None:
            raise HTTPException(404, "no such call")
        return conv

    def turn(self, conv: Conversation, audio: np.ndarray) -> Iterator[str]:
        t0 = time.perf_counter()
        heard = self.stt.transcribe(audio)
        # First, so details given in this turn are redacted from the transcript.
        turn = conv.respond(heard.text, heard.alternatives, heard.unsure)
        shown = scrub_text(heard.text, tuple(conv.protected))
        yield _line({"type": "heard", "text": shown, "stt_ms": round(heard.compute_ms)})
        yield _line({"type": "route", "route": turn.route.kind.value})
        first = True
        for piece in turn.pieces():
            chunks = speech_chunks(piece.text) if piece.source == "model" else [piece.text]
            for text in chunks:
                speech = self.tts.synthesize(text)
                row = {
                    "type": "say",
                    "text": text,
                    "source": piece.source,
                    "audio": _b64(speech.samples),
                    "tts_ms": round(speech.compute_ms),
                }
                if first:
                    row["first_audio_after_upload_ms"] = round((time.perf_counter() - t0) * 1000)
                    first = False
                yield _line(row)
        usage = turn.usage
        yield _line(
            {
                "type": "done",
                "handoffs": list(conv.handoffs),
                "end_call": turn.end_call,
                "model_cost_micro_usd": usage.cost_micro_usd if usage else 0,
                "blocked": list(turn.blocked),
            }
        )

    def callbacks(self) -> list[dict[str, Any]]:
        rows = []
        for item in self.queue.all():
            row = {k: v for k, v in vars(item).items() if not k.startswith("_")}
            rows.append(row)
        return rows


def _b64(samples: np.ndarray) -> str:
    return base64.b64encode(wav_bytes(samples)).decode()


def _line(obj: dict[str, Any]) -> str:
    return json.dumps(obj) + "\n"


def create_app(demo: Demo) -> FastAPI:
    app = FastAPI(title="s20 voice receptionist: local demo", docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/", response_class=HTMLResponse)
    def page() -> str:
        return PAGE.read_text(encoding="utf-8")

    @app.post("/api/calls")
    def start(property: str = "beach-resort") -> dict[str, Any]:
        return demo.start(property)

    @app.post("/api/calls/{call_id}/turn")
    async def turn(call_id: str, request: Request) -> StreamingResponse:
        conv = demo.conversation(call_id)
        body = await request.body()
        if len(body) > MAX_UPLOAD:
            raise HTTPException(413, "too long")
        try:
            audio = read_wav(body)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return StreamingResponse(demo.turn(conv, audio), media_type="application/x-ndjson")

    @app.post("/api/calls/{call_id}/say")
    def say(call_id: str, text: str) -> StreamingResponse:
        """A typed caller line, spoken by a synthetic caller voice, then handled like microphone audio."""
        conv = demo.conversation(call_id)
        if demo.caller_voice is None:
            raise HTTPException(400, "no synthetic caller voice loaded")
        if not text.strip() or len(text) > 300:
            raise HTTPException(400, "1 to 300 characters")
        audio = demo.caller_voice(text)

        def stream() -> Iterator[str]:
            yield _line({"type": "caller_audio", "audio": _b64(audio)})
            yield from demo.turn(conv, audio)

        return StreamingResponse(stream(), media_type="application/x-ndjson")

    @app.get("/api/callbacks")
    def callbacks() -> list[dict[str, Any]]:
        return demo.callbacks()

    @app.post("/api/callbacks/{item_id}/{decision}")
    def decide(item_id: str, decision: str, staff: str) -> dict[str, Any]:
        try:
            if decision == "approve":
                demo.queue.approve(item_id, staff)
            elif decision == "reject":
                demo.queue.reject(item_id, staff)
            else:
                raise HTTPException(400, "approve or reject")
        except (ApprovalError, KeyError) as exc:
            raise HTTPException(403, str(exc)) from exc
        return {"ok": True}

    return app


def main() -> None:  # pragma: no cover - needs the speech extras and a browser
    import os

    import uvicorn

    from voicedesk import dialog
    from voicedesk.extractive import extractive_answer
    from voicedesk.gateway_client import ScriptedModelClient
    from voicedesk.router import maybe_emergency
    from voicedesk.stt import RETRY_STT_MODEL, WhisperSTT
    from voicedesk.tts import fixed_texts, kokoro_tts

    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    knowledge = Knowledge()
    tts = kokoro_tts()
    tts.precache(fixed_texts(dialog, PROPERTIES))
    caller = kokoro_tts(voice="am_michael")
    demo = Demo(
        WhisperSTT(second_pass=RETRY_STT_MODEL, recheck=maybe_emergency),
        tts,
        ScriptedModelClient(extractive_answer),
        knowledge,
        CallbackQueue(),
        caller_voice=caller.engine,
    )
    print(f"Demo console ready: http://{HOST}:{PORT} (Ctrl+C to stop)", flush=True)
    uvicorn.run(create_app(demo), host=HOST, port=PORT, log_level="warning")


if __name__ == "__main__":  # pragma: no cover
    main()
