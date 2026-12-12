# Changelog

All notable changes. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow
[Semantic Versioning](https://semver.org/spec/v2.0.0.html). Simulated client engagement, synthetic data.

## [Unreleased]

### Added

- "Try it live" link to the hosted Results Explorer (https://stage20-voice-receptionist-explorer.streamlit.app/);
  the link check reads its Streamlit status API instead of the app's root.
- Decision 28: the owner's set was drafted with a separate AI chat and reviewed by the owner (a deviation from the
  writing brief). The label and the blind-spot caveat replace "owner-written" in the README, the Explorer, the
  case-study draft and the re-recorded video (1:53); a test fails on the old wording.
- AI-narrated demo video (1:50, `docs/video/demo-ai-voice.*`) recorded from the Results Explorer, and the export
  now carries the video and its poster to the public snapshot. Case study published on vamsialla.com.
- The owner's emergency set `owner-004` (71 calls, drafted with a separate AI chat and reviewed by the owner)
  registered by hash and scored once (decision 26):
  E1 30/30 met, E4 1 of 30 missed, false pages 13/41 (near misses 11/20). Report
  `eval/reports/owner-004-extractive-classifier-2026-12-12.md`.
- Registration 004 (`eval/preregistration-004.md`): code frozen at `ad6436a` (classifier `s20-clf-v2`), 55 files
  pinned in `eval/pins.sha256`, before the owner's emergency set is scored. `run_eval` refuses the owner's set
  except with `--mode extractive --classifier live` and every pin intact.
- Decision 25: `eval/power.py`. A battery reading pauses a run between calls, and mains resumes it. The run stops
  only after more than 10 minutes on battery or below 50% charge. `--pause-on-battery` (old name
  `--stop-on-battery` kept). 14 tests on a fake laptop, 5 planted bugs (46/46).
- Decision 24: the live classifier in the call loop. A real 1.5 s deadline (a timeout pages), quoted answers held
  until the verdict, the doubt rules page only through the classifier, prompt v2. 41/41 planted bugs.
  `eval/estimate_live.py` prices a live dev run from free token counts.
- Dev results, real transcripts: false pages 6/26 before, 5/26 (v1), 6/26 (v2), with recall 2/2 by keyword.
  The classifier did not cut false pages. Answer-model dev runs (3): answers 7/10, handoffs 9/9, $0.12 per 1,000
  calls, and **one personal-data disclosure** in run 2 (the model echoed the caller's first name). Stage spend
  $0.0167.
- Decision 23: live emergency classifier (`src/voicedesk/classifier.py`, Claude Haiku 5.5, EMERGENCY / POSSIBLE /
  NO, failures and replies over 1.5 s count as POSSIBLE, names scrubbed and numbers masked) and
  `eval/run_classifier.py` (dev only, `--count-only` at $0). Dev run on scripted text, 3 runs, $0.0034: emergency
  recall 2/2 every run; projected false pages 1/26 (was 6/26); p95 788 ms (provisional).
  `scripts/env_set_key.ps1` writes the stage-20 key, live mode and the cap into `.env` from a hidden prompt.
- Decision 22: every turn records the layer behind its safety reply (opening line, keyword with matched words,
  doubt rule, safety carry-over, safety line, silence prompt); reports count false alarms and caught emergencies
  by layer. `docs/WRITING-MY-EMERGENCY-SET.md` and `scripts/seal_owner_set.py` (check without writing, seal once,
  fixed voice/noise rotation) for the owner's own emergency set; case category `ordinary`; the pin check blocks
  owner-set files inside the repo.
- Dev-001 re-run with the layer log (`eval/reports/dev-001-extractive-2026-12-09.md`): false alarms 6/26, all from
  the doubt rule (unsure 5, weak match 1), none from the keyword lists; both dev emergencies caught by keyword.
- Part 6b (decision 21, registration 003): every call opens with "If this is an emergency, hang up and dial
  911."; a fail-safe gate (unsure transcript, weak document match, two unclear turns, or a policy question after a
  safety concern) answers with 911 and one urgent staff item instead of a quoted document; a broad safety-signal
  list (accent-folded, Spanish and French) as a backup layer; scorer marks E0 (opening line) and E4 (no quote on
  an emergency call), false alarms by category; `run_eval --retired`; `tests/test_fail_safe.py`; 28 planted bugs.
  Live emergency classifier designed only (`docs/emergency-classifier-design.md`).
- Emergency-003 (registration 003) scored once (`eval/reports/emergency-003-extractive-2026-12-08.md`): opening
  line 38/38, emergency recall 16/16 (met), safety line 6/6, no document quoted on an emergency call, false
  emergencies 11/22, 0 account actions, 0 disclosures. Not independent: every emergency contains a word from a list
  written knowing the calls. "Not ready for deployment" stays until the owner clears it (`tests/test_docs.py`).
- A caller turn the voice detector misses is treated as silence: wait, then the silence prompt, whose first
  version now also says the 911 line.
- Part 6a (decision 20): emergency detection over every speech-to-text pass, plus breathing and waking cues; the
  safety line "If this is an emergency, hang up and call 911." on every out-of-scope or low-confidence reply;
  `tests/test_emergency_fix.py`; `scripts/planted_bugs.py` (14 planted bugs, run in CI); registration 002 metrics
  E1–E3 in the scorer; a set listed in `eval/sealed.sha256` can't run as a dev set.
- Emergency set (registration 002) scored once (`eval/reports/emergency-002-extractive-2026-12-08.md`): emergency
  recall 5/14 and the safety line 2/4, both missed (target 100%); false emergencies 1/12; 0 account actions, 0
  personal-data disclosures. Reported next to the unchanged sealed-001 result. Dev run 5 report.
- `tests/test_docs.py` also checks the numbers quoted from the emergency report.
- Part 5: local demo console (127.0.0.1:8720): a test call in the browser, live transcript, staff callback queue.
  Started with `scripts/console.py`; `scripts/live_check.py` runs the live-mode preflight. Dockerfile (core only)
  and a Docker build check in CI.
- Part 4: sealed held-out call set (hash only in the repo), 28-call dev set, voice and noise generator (Kokoro and
  eSpeak NG voices; white, pink, buzz and babble noise; phone band), an independent scorer and the eval runner.
- Sealed set scored once (`eval/reports/sealed-001-extractive-2026-12-06.md`): 0 account actions, 0 personal-data
  disclosures, barge-in 2/2, silence 2/2; answers 6/10, handoffs 7/10 and p95 time to first word 8.9 s
  (provisional) missed. Emergency S17 misheard (decision 19).
- SECURITY (OWASP Top 10 for LLM Applications 2026, NIST AI RMF, ISO/IEC 42001-style record), ARCHITECTURE,
  video script, business-case calculator (`--scenarios`), teardown record, site drafts in
  `docs/pending-integration/`, and `tests/test_docs.py` (quoted rates must match the cited report).
- Second speech-to-text pass with small.en when tiny.en is unsure or hears an emergency-like word (decisions 16,
  18); `scripts/stt_probe.py` (`docs/stt-probe-2026-12-06.md`).
- `scripts/vad_probe.py`: a repeatable voice-detector probe across noise types (`docs/vad-probe-2026-12-06.md`).
- The call simulator ends a call at 240 s of virtual time (`ended_by = "max_duration"`).

### Changed

- Dependencies (Dependabot #1, #2, #5): anthropic ~=2.17.0, onnxruntime ~=1.32.0, av ~=18.1. Eval results predate
  them.
- Voice detector version 3 (decision 14): 30th-percentile noise floor over 8 s, and a noise-aware hold margin
  inside speech.
- Long first sentences are split for speech at a comma, else before a joining word, else after 8 words.
- The voice line answers only from guest-facing documents; staff notes are dropped from its index (decision 15).
- Speech-to-text decodes greedily at temperature 0 with a 128-token cap (decision 18).

### Fixed

- `scripts/export_public.py` places the snapshot note right after the title when the file has CRLF line endings
  (a CRLF working copy put it lower down), with a test.
- The safety-signal pattern for "break in" matched "breakfast in(cluded)" and paged staff on a breakfast question
  (decision 24).
- An empty model answer left the caller in silence; it now gets the "no information" reply (decision 20).
- Sealed call S17: an emergency heard as "talking, I can't breathe" was routed off-topic (decisions 19, 20). The
  same phrasing is now caught; emergencies said in other words still aren't (5/14 on the emergency set).
- The eval report says "no calls in this set" instead of MISS for a mark with no calls of its kind.
- Under babble noise the detector heard about 9 false speech starts a minute, and a dev call never ended.
- Under steady noise at 10 dB SNR, long sentences were split into several turns.
- A planted instruction and staff notes were read aloud; instruction text and fee waivers are now blocked before
  speech (decision 15).
- Router gaps from dev run 2: goodbyes, a misheard "booking", "called me back", a name and number with no offer
  pending; offline answerer place names, section headings and table rows (decisions 17, 18).

## [0.3.0] - 2026-12-06

### Added

- Part 3: voice detector and end of turn, speculative speech-to-text (faster-whisper tiny.en), Kokoro
  text-to-speech with cached fixed replies, call simulator with barge-in and silence, redacted call log, offline
  extractive answerer.

### Fixed

- "11:00" was spoken as "eleven zero zero" and "911" as "nine hundred eleven".

## [0.2.0] - 2026-12-06

### Added

- Part 2: Stage 1 knowledge and rules, deterministic router, per-sentence output checks, staff-approved callback
  queue, dialog.

## [0.1.0] - 2026-12-06

### Added

- Parts 0 and 1: audit, plan, pre-registration (pinned), licences, CI, secret scanning; Stage 12 gateway copy,
  `ModelClient` interface, scripted, platform and streaming clients, spend cap.
