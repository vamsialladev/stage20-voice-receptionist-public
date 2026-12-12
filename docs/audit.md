# Step 0: Audit of earlier stages for reusable pieces

> Stage 20 of a simulated client engagement for a fictional hotel group. Synthetic data only.
> Audit done 2026-12-06 by reading the repositories on this laptop (read only; nothing in them was changed).

| Stage | Repo and commit read | What I reuse | How |
|---|---|---|---|
| 1 Knowledge Assistant | `hotel-ops-assistant` @ `a5b55fc` | The synthetic hotel documents (`data/raw/beach-resort`, `mountain-lodge`, `shared`) and the BM25 keyword retriever (`src/retrieve.py`, `src/ingest.py`) with its synonyms and compound normalisation ("checkout" = "Check-out"). Pattern: manager/escalation rules quoted from documents (`src/escalation.py`), grounding check (`src/grounding.py`). | Copied at a pinned commit by `scripts/sync_sources.py` (same approach as Stage 2's `sync_policy.py`), with a `--check` mode in CI. Text documents only: the PDFs need an extra parser and are left out (recorded as a limitation). |
| 2 Guest Request Agent | `guest-request-agent` @ `9d64447` | Patterns, not code: the model only *proposes*, staff approve (`src/approval.py`); PII redaction before any write (`src/pii.py`); planted-instruction quarantine (text from a caller is data, not instructions); deterministic checks before the model. | Re-written small for voice (callback requests instead of email replies). No booking tools at all: phone callers are not authenticated, so the voice system has no access to bookings. |
| 12 AI Platform gateway | `stage12-ai-platform` @ `efd713d` | The gateway: provider port (`providers/base.py`), Anthropic provider, mock provider, cost table (micro-USD), spend cap, redaction, error kinds and failover. | Copied whole at the pinned commit into `src/aiplatform/` by `scripts/sync_sources.py` (unchanged; `--check` in CI). Stage 20 calls it only through a small interface, `voicedesk.model.ModelClient`, so it can be switched to the Stage 17 gateway later. |
| 14 Voice + red team (extra, read only) | `stage14-voice-redteam` @ `4e73a1b` | Licence notes already read for faster-whisper, eSpeak NG; the pinned gitleaks image and pre-push hook; the `av~=18.0` cap needed by faster-whisper 1.2.1. | Hook and secret-scan workflow copied (noted in the files). |

## Gaps found

1. **The Stage 12 gateway has no streaming.** `Platform.chat` returns the whole answer, and its output guardrail judges
   the whole text before returning. Voice needs the first sentence early. Decision 2 (in `docs/DECISIONS.md`): a
   small streaming extension lives in *this* repo (`voicedesk/gateway_stream.py`), next to the unchanged copy, and
   uses the copy's cost table and spend cap. Each sentence passes Stage 20's own output checks before it is spoken.
   The non-streaming path through `Platform.chat` stays available and is measured too, so the gain from streaming is
   a measured number, not a claim.
2. **Stage 17 gateway is not on this laptop** (being built in another session). Switching to it is an integration
   item, made easy by the `ModelClient` interface.
3. **No telephony.** A real phone line (for example a paid telephony provider) costs money and would make a number
   public. Not used. Calls are simulated: recorded synthetic audio is streamed into the same pipeline a phone
   adapter would feed, in real-time-sized chunks (20 ms). A browser "softphone" page on localhost is used for the
   demo video. A phone adapter is an integration item that needs the owner's approval and spend.
4. **The Stage 1 PDFs** (fire safety scan, menus, events) need OCR or a PDF parser; left out for now.
