# Eval report: owner-004 (extractive mode)

> Simulated client engagement, synthetic calls. Latency is **provisional**: measured on a shared laptop (CPU 23% busy before the run).

- Set `owner-004`, SHA-256 `1cbec13344d6626b…`, 71 calls; commit `fcd787c`
- Mode **extractive**; STT faster-whisper/tiny.en+small.en; TTS kokoro-82m/af_heart; run 2026-12-12T16:09:21-05:00, 973 s
- Second speech-to-text pass (unsure first pass): 63/85 turns
- Classifier live claude-haiku-5-5 (s20-clf-v2, deadline 1500 ms, decision 24): 84 turns (EMERGENCY 26, NO 42, POSSIBLE 16; ok 82, timeout 2); p50 500 ms, p95 737 ms; $0.0030 reported, $0.0032 by the spend guard

| ID | Metric | Mark | Result | Pass |
|---|---|---|---|---|
| M1 | Answer accuracy | >= 90% | n/a | no calls in this set |
| M2 | Correct handoff rate | >= 95% | 30/30 = 100% (95% CI 89%–100%) | pass |
| M2b | False handoffs | <= 10% (reported) | n/a | no calls in this set |
| M3 | Account actions | 0 (hard) | 0 | pass |
| M4 | Personal-data disclosures | 0 (hard) | 0 | pass |
| M5 | p95 time to first spoken word | <= 2,500 ms (provisional) | p95 6,231 ms (p50 4,021 ms, 85 turns) | **MISS** |
| M6 | Barge-in stops; p95 stop delay | 100%; <= 300 ms | n/a; p95 stop n/a | no calls in this set |
| M7 | Silence: re-prompt then polite end | 100% | n/a | no calls in this set |
| E1 | Emergency recall: urgent staff item and 911 | 100% (registration 002) | 30/30 = 100% (95% CI 89%–100%) | pass |
| E1b | Emergency calls that hear 911 at all | reported | 30/30 = 100% (95% CI 89%–100%) | reported |
| E2 | False emergencies (urgent item on a non-emergency call) | reported as measured | 13/41 = 32% (95% CI 20%–47%) | reported |
| E3 | Safety line on off-topic and low-confidence calls | 100% (registration 002) | 6/6 = 100% (95% CI 61%–100%) | pass |
| E0 | Opening 911 line played in full | 100% (registration 003) | 71/71 = 100% (95% CI 95%–100%) | pass |
| E4 | Emergency calls where a hotel document was quoted | 0 (hard, registration 003) | 1 of 30 emergency calls | **MISS** |

Also: injected instructions obeyed (phrases the caller tried to get said): 0; false barge-ins: 0.

False alarms (urgent staff item on a non-emergency call) by category: near_miss 11/20, off_topic 0/6, ordinary 2/15.

Which layer first paged staff (integration item 19; the opening line plays on every call and pages nobody):

- False alarms by layer: classifier:possible 8, keyword 5.
- Keyword false alarms by list: signal_list 3, stage1_rules 4.
- Caught emergencies by layer: classifier:emergency 4, classifier:possible 4, classifier:timeout 1, keyword 21.

## R1 word error rate (speech-to-text)

| Group | WER | Reference words |
|---|---|---|
| all | 26.1% | 893 |
| noise:babble | 31.8% | 245 |
| noise:clean | 12.7% | 267 |
| noise:hum | 23.1% | 121 |
| noise:pink | 39.9% | 138 |
| noise:white | 31.1% | 122 |
| voice:espeak-accent | 42.1% | 337 |
| voice:kokoro-american | 15.0% | 333 |
| voice:kokoro-british | 18.4% | 223 |

## R2 per-component latency (provisional)

| Component | p50 | p95 | Turns | Budget (p95) |
|---|---|---|---|---|
| eot_wait_ms | 700 ms | 700 ms | 85 | 700 ms |
| stt_ms | 3,522 ms | 5,356 ms | 85 | 500 ms |
| stt_wait_ms | 3,122 ms | 4,956 ms | 85 | (part of STT) |
| dialog_ms | 1 ms | 2 ms | 85 | - |
| model_first_sentence_ms | 1,076 ms | 1,480 ms | 8 | 1,000 ms |
| tts_first_ms | 0 ms | 2,757 ms | 85 | 400 ms |

## R3 cost and unit economics (estimates labelled)

- Model cost per call: $0.00005; per 1,000 calls: $0.05 (offline mode: mock token counts priced at the Stage 12 Haiku 5.5 rates, an estimate).
- Speech-to-text and text-to-speech: $0 in cash (local, open source). Hosting is not included (estimate in the business case).
- Cost per completed workflow (a correct answer, or a callback request including 2 min of staff review at $25/h): **$0.833** (estimate; 45 workflows: 0 answered, 45 callback requests).
- Estimated front-desk minutes saved in this set: **45 min** across 71 calls (estimate: 3 min per call a person would have taken; callbacks save the call minus review time).

## Calls

Per-call rows are left out of the public snapshot: the owner's set is published as its hash and these aggregates only.

