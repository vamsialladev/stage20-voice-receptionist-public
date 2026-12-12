from __future__ import annotations

import base64
import json

import numpy as np
import pytest
from fastapi.testclient import TestClient

from voicedesk import dialog
from voicedesk.callbacks import APPROVED, PENDING, CallbackQueue
from voicedesk.gateway_client import ScriptedModelClient
from voicedesk.knowledge import Knowledge
from voicedesk.stt import ScriptedSTT
from voicedesk.tts import ScriptedTTS, fixed_texts
from voicedesk.web import HOST, PORT, Demo, create_app, read_wav, wav_bytes

KNOWLEDGE = Knowledge()


def client(texts: list[str], voice: bool = True) -> tuple[TestClient, Demo]:
    tts = ScriptedTTS()
    tts.precache(fixed_texts(dialog, ["beach-resort", "mountain-lodge"]))
    demo = Demo(
        ScriptedSTT(texts, compute_ms=100),
        tts,
        ScriptedModelClient(lambda r: "Standard check-out is 11:00 AM [1]."),
        KNOWLEDGE,
        CallbackQueue(),
        caller_voice=(lambda text: np.zeros(1600, np.float32)) if voice else None,
    )
    return TestClient(create_app(demo)), demo


def lines(resp) -> list[dict]:
    return [json.loads(x) for x in resp.text.splitlines() if x]


def test_local_only_port_and_wav_round_trip() -> None:
    assert (HOST, PORT) == ("127.0.0.1", 8720)
    x = (0.5 * np.sin(np.arange(8000) / 3)).astype(np.float32)
    back = read_wav(wav_bytes(x, 8000))
    assert len(back) == 16000 and np.max(np.abs(back)) == pytest.approx(0.5, abs=0.01)
    with pytest.raises(ValueError):
        read_wav(b"not a wav")


def test_page_and_a_policy_turn_streams_pieces() -> None:
    c, _ = client(["What time is check-out?"])
    assert "Simulated client engagement" in c.get("/").text
    start = c.post("/api/calls", params={"property": "beach-resort"}).json()
    assert "automated assistant" in start["text"] and base64.b64decode(start["audio"])[:4] == b"RIFF"
    rows = lines(c.post(f"/api/calls/{start['call_id']}/turn", content=wav_bytes(np.zeros(16000, np.float32))))
    kinds = [r["type"] for r in rows]
    assert kinds[:2] == ["heard", "route"] and kinds[-1] == "done"
    says = [r for r in rows if r["type"] == "say"]
    assert says[0]["text"] == "Standard check-out is 11:00 AM." and "first_audio_after_upload_ms" in says[0]
    assert rows[-1]["model_cost_micro_usd"] > 0


def test_typed_caller_line_and_staff_approval() -> None:
    c, demo = client(["Can someone call me back?", "My name is Sam Rivera, 555 555 0123."])
    call = c.post("/api/calls", params={"property": "mountain-lodge"}).json()["call_id"]
    first = lines(c.post(f"/api/calls/{call}/say", params={"text": "Can someone call me back?"}))
    assert first[0]["type"] == "caller_audio" and any(r.get("route") == "callback_request" for r in first)
    second = lines(c.post(f"/api/calls/{call}/say", params={"text": "My name is Sam Rivera, 555 555 0123."}))
    assert "Rivera" not in second[0].get("text", "") + json.dumps(second[1])  # transcript shown redacted
    items = c.get("/api/callbacks").json()
    assert len(items) == 1 and items[0]["status"] == PENDING
    item = items[0]["id"]
    assert c.post(f"/api/callbacks/{item}/approve", params={"staff": "ai-receptionist"}).status_code == 403
    assert c.post(f"/api/callbacks/{item}/maybe", params={"staff": "night-manager"}).status_code == 400
    assert c.post(f"/api/callbacks/{item}/approve", params={"staff": "night-manager"}).json() == {"ok": True}
    assert c.get("/api/callbacks").json()[0]["status"] == APPROVED
    assert c.post(f"/api/callbacks/{item}/reject", params={"staff": "front-desk"}).status_code == 403
    assert demo.queue.all()[0].decided_by == "night-manager"


def test_bad_requests_are_refused() -> None:
    c, _ = client([], voice=False)
    assert c.post("/api/calls", params={"property": "city-hotel"}).status_code == 400
    assert c.post("/api/calls/nope/turn", content=wav_bytes(np.zeros(160, np.float32))).status_code == 404
    call = c.post("/api/calls").json()["call_id"]
    assert c.post(f"/api/calls/{call}/turn", content=b"junk").status_code == 400
    assert c.post(f"/api/calls/{call}/turn", content=b"0" * (16_000 * 2 * 60 + 1)).status_code == 413
    assert c.post(f"/api/calls/{call}/say", params={"text": "hi"}).status_code == 400
    c2, _ = client([])
    call2 = c2.post("/api/calls").json()["call_id"]
    assert c2.post(f"/api/calls/{call2}/say", params={"text": " "}).status_code == 400
