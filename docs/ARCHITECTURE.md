# Architecture

> Stage 20 voice receptionist. Simulated client engagement, synthetic data.

## System

```mermaid
flowchart LR
    caller([Caller audio<br/>20 ms frames]) --> vad[Voice detector<br/>audio.py]
    vad --> eot[End of turn<br/>700 ms silence]
    vad -- speech while talking --> barge[Barge-in:<br/>stop audio, cancel model]
    eot --> stt[Speech-to-text<br/>faster-whisper tiny.en]
    stt -- unsure --> stt2[Second pass<br/>small.en]
    stt2 --> router
    stt --> router{Router<br/>fixed rules}
    router -- emergency --> urgent[Fixed 911 message<br/>+ urgent staff item]
    router -- account / privacy / person / complaint --> fixed[Fixed reply<br/>+ callback offer]
    router -- callback details --> queue[(Callback queue<br/>staff approve)]
    router -- policy question --> search[Keyword search<br/>Stage 1 public documents]
    search --> model[ModelClient<br/>Stage 12 gateway copy]
    model --> sentences[Sentence assembler<br/>+ per-sentence checks]
    sentences -- blocked --> fixed
    urgent --> tts[Text-to-speech<br/>Kokoro, cached fixed replies]
    fixed --> tts
    sentences --> tts
    tts --> out([Audio to caller])
    model -. cost .-> ledger[(Cost ledger<br/>spend cap)]
    tts -. timings .-> log[(Redacted call log)]
```

## One policy turn, step by step

```mermaid
sequenceDiagram
    participant C as Caller
    participant V as Detector
    participant S as Speech-to-text
    participant D as Dialog (router, search, checks)
    participant M as Model (gateway)
    participant T as Text-to-speech
    C->>V: "What time is check-out?" (frames)
    V-->>S: 300 ms of silence: start transcribing (speculative)
    V-->>D: 700 ms of silence: end of turn
    S->>D: text
    D->>D: route = policy question, search passages
    D->>M: prompt (caller words marked as data) + passages
    M-->>D: streamed tokens
    D->>D: first full sentence, checked (no personal data, no action claim, numbers grounded)
    D->>T: "Standard check-out is 11 AM."
    T->>C: first audio (time to first word measured from the caller's last voiced frame)
    M-->>D: rest of the answer, checked sentence by sentence
    D->>T: "That's from the Hotel Group Brand Standards."
```

1. Caller audio arrives as 20 ms frames (a phone adapter would deliver the same; here a simulator does).
2. The voice detector tracks the noise floor (30th percentile of the last 8 s); three frames 12 dB above it start
   speech. Inside speech a lower, noise-aware margin keeps quiet syllables in the turn (decision 14).
3. After 300 ms of silence, speech-to-text starts on what was said so far; if the caller goes on, it is discarded.
4. After 700 ms of silence the turn ends; the transcript is usually ready by then. If tiny.en is unsure (mean
   log-probability below −0.5) or heard nothing, small.en transcribes the same audio again (decision 16).
5. The router decides with fixed rules. Only policy questions reach the model.
6. Keyword search (Stage 1's retriever over Stage 1's guest-facing documents; staff notes are excluded, decision 15)
   returns up to four passages.
7. The model streams; each complete sentence is checked before it is spoken.
8. Text-to-speech starts on the first sentence while the model writes the next.
9. If the caller speaks while the receptionist talks, audio stops at the next frame and the model stream is
   cancelled (billed for what was generated).
10. One redacted log record per call: routes, handoffs, blocked sentences, cost, per-component latency.

## Components

| Component | File | Reused from | Notes |
|---|---|---|---|
| Frames, detector, end of turn | `src/voicedesk/audio.py` | new | Energy detector, percentile floor, noise-aware hold margin (decisions 4, 14) |
| Speech-to-text | `src/voicedesk/stt.py` | new | faster-whisper tiny.en, int8, CPU; small.en again when tiny.en is unsure (decisions 11, 16) |
| Public documents filter | `src/voicedesk/knowledge.py` | new | Staff notes never reach a caller (decision 15) |
| Router | `src/voicedesk/router.py` | Stage 1 emergency and manager rules | Deterministic (decision 8) |
| Knowledge | `src/voicedesk/knowledge.py`, `policy/` | Stage 1 v1.6.0 (copied) | Keyword search only |
| Answer prompt and sentences | `src/voicedesk/answer.py` | Stage 2 "caller words are data" | Streaming sentence assembler |
| Output checks | `src/voicedesk/safety.py` | Stage 1 grounding and PII | Per sentence, before speech |
| Callback queue | `src/voicedesk/callbacks.py` | Stage 2 "model proposes, staff approve" | Only named staff approve |
| Model interface | `src/voicedesk/model.py`, `gateway_client.py` | Stage 12 gateway (copied) | Scripted, Stage 12 platform, streaming clients |
| Text-to-speech | `src/voicedesk/tts.py` | new | Kokoro-82M, cache for fixed replies (decision 12) |
| Call simulator | `src/voicedesk/callsim.py` | new | Virtual clock, measured compute (decision 10) |
| Eval | `eval/` | Stage 3 practice (sealed set, independent scorer) | Pre-registered marks |

## Scaling path (Roadmap)

| Step | What changes | Why |
|---|---|---|
| Phone line | A telephony adapter (SIP or a provider's media stream) feeding the same 20 ms frames, with echo cancellation | Not built: costs money and needs a public number (decision 1) |
| Faster speech | GPU or a faster text-to-speech model; a larger speech-to-text model with the time saved | Text-to-speech is most of the wait on this laptop |
| Stage 17 gateway | A `ModelClient` for the Stage 17 gateway; the rest stays | The interface was built for this switch |
| Many lines | One process per concurrent call (CPU-bound speech), a queue in front, callback queue in a database | The simulator shows per-call compute; one CPU core per call is a rough budget |
