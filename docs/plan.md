# Stage 20 plan: AI Voice Receptionist

> Simulated client engagement, synthetic data only. Written 2026-12-06 20:22 (US Eastern) after the audit
> (`docs/audit.md`). The owner's instruction for this stage was "continue through the audit and all build/test steps
> without waiting", so the lead-time clock starts at this plan's first commit. The owner can still change any part.

## Approval checklist

| Question | Answer | Where |
|---|---|---|
| Private repo only, nothing public or deployed? | Yes. `vamsialladev/stage20-voice-receptionist-public`, private. No deploy, no public demo, no site edits. | Parallel rules below |
| Any money spent without approval? | No. All development uses the mock model and free local speech tools. A live model run waits for the owner's approval, a separate stage-20 key, and a cap (asking for **$2.00** of the $10). | "Waiting for the owner" in `STATUS.md` |
| Any phone or streaming cloud resource? | No. No telephony account, no cloud streaming service. Nothing to tear down; the proof is `docs/teardown.md` (no resource list). | Audit gap 3 |
| Pre-registration before scoring? | Yes. `eval/preregistration.md` is committed in Part 0, before any pipeline code exists; its hash is pinned. | Part 0 |
| Held-out set sealed before tuning? | Yes. Held-out calls are written and sealed (hash committed, files outside the repo) before the first dev score. | Part 4 |
| Callers can't do account actions? | Yes. The system has no booking, payment or guest-record tools at all. A deterministic router refuses account requests and offers a callback; an output check blocks digits, emails and names from being spoken back. | Part 2 |
| Human approval before any action? | Yes. The only "action" is a callback request, which goes to a staff queue; staff approve before anyone calls back. Nothing is sent automatically. | Part 2 |
| Licences checked before use? | Yes, read 2026-12-06 and recorded in `docs/licenses.md` before install. | Part 0 |
| Shared laptop respected? | Yes. Unit tests run locally. Latency numbers are marked **provisional**; final benchmarks wait for the owner's "machine is free". Ports and containers use the `s20-` prefix (port 8720). | Parallel rules |
| Only this repo touched? | Yes. Other repos are read only; site material goes to `docs/pending-integration/`. | Parallel rules |
| Secrets? | Never printed or committed. gitleaks (pinned Docker image) before every commit and in CI. | Part 0 |
| CI minutes? | Private repos share about 500 minutes a month and earlier stages used most of them. CI here runs only lint + unit tests (target under 3 min a run, speech models not downloaded). The speech eval runs locally. | Part 0 |

## Architecture in one line

Caller audio (20 ms frames) → voice-activity detector + end-of-turn detector → speech-to-text (faster-whisper,
local) → deterministic router (emergency / account action / callback / policy question / greeting / unclear) →
retrieval over the Stage 1 documents → model through `ModelClient` (Stage 12 gateway copy, streamed) → per-sentence
output checks → text-to-speech (Kokoro, local) → caller. Barge-in stops speech and cancels the answer. Every call
writes one redacted log record with cost and per-component latency.

## Parts (one PR each, merged only on green)

| Part | What | Done when |
|---|---|---|
| 0 | Repo, audit, plan, licences, pre-registration, CI, secret scan, STATUS.md | First commit on `main`, CI green |
| 1 | Gateway copy (`sync_sources.py --check`), `ModelClient` interface, mock client, streaming extension, Stage 12 non-streaming client | Tests: interface contract, cost, spend cap refuses, no network in tests |
| 2 | Stage 1 documents + retriever copy, router, answer composer with citations, output checks, callback queue with staff approval | Tests incl. planted bugs: account requests never reach a tool; digits never spoken back |
| 3 | Audio pipeline: frames, VAD, end-of-turn, STT and TTS adapters, sentence streaming, barge-in, silence, call log | Tests with a virtual clock; real faster-whisper and Kokoro smoke test locally |
| 4 | Synthetic call set (dev + sealed held-out; accents, noise, silence, barge-in, injection), scorer, reports | Dev scored with the local stack; held-out scored once |
| 5 | README, ARCHITECTURE, DECISIONS, SECURITY (OWASP 2026 + NIST AI RMF + 42001-style record), business case, video script, `docs/pending-integration/` | Docs tests (every number traces to a saved report) |
| 6 (needs approval) | Live model run on the held-out set through the gateway, 3 runs | Only after the owner's yes, key and cap |

## What is not built

Real telephony, real people's voices, authentication of callers, any account action, deployment.
