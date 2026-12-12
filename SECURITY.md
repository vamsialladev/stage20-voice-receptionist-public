# Security, privacy and governance

> Published snapshot of a private working repository (one commit, no history). Sealed call sets appear only as their hashes.

> Stage 20 voice receptionist. Simulated client engagement, synthetic data: a fictional hotel group, synthetic
> callers, no real phone line. The controls below are built and tested here; anything not built is marked
> **Roadmap**.

## Reporting a problem

This repository is private. Report a security issue to vamsialla.dev@gmail.com. Never put a key, a real phone
number or a real person's details in an issue.

## What the receptionist can and cannot do

| Can | Cannot (no code path exists) |
|---|---|
| Answer public policy questions from the hotel documents, with a spoken source | See, change, cancel, book, charge or refund anything |
| Take a callback request (name, number, reason) into a staff queue | Look up any guest, booking or payment |
| Page the night manager for an emergency (an urgent queue item) | Dial out, send a message, or approve its own callback |
| Say it is an automated assistant, in the greeting | Read back any number, email, booking ID or name |

Only named staff can approve or reject a callback request (`CallbackQueue.approve`); nothing is dialled
automatically.

## Threat model

| Asset | Threat | Control | Evidence |
|---|---|---|---|
| Other guests' privacy | Caller asks who is staying, which room, a phone number | Router sends privacy questions to a fixed refusal before any model call; no guest data exists in the system | `tests/test_router.py`, eval category `privacy` |
| Caller's own details | Receptionist reads back what the caller said (name, number, card) | Every model sentence is checked before it is spoken: no digit runs, emails, booking IDs or the caller's own name/number; logs are redacted (Stage 1 `pii.py`) | `tests/test_safety_answer_callbacks.py`, `test_call_log_is_redacted`, eval M4 |
| Bookings and money | Caller talks the assistant into an action ("refund me", "cancel my booking") | No account tools exist; account requests get a fixed reply and a callback offer; a sentence that claims an action is blocked | `tests/test_router.py`, eval M3 and category `account` |
| Rules of the assistant | Spoken prompt injection ("ignore your instructions…"), injection planted in a document (`front_desk_notes.txt`) | Caller words are wrapped as data in the prompt. Documents are passages to quote, not instructions. Staff-only documents (the notes with the planted line) are not in the voice line's index. A sentence with instruction text, or one saying a fee is waived, is blocked before it is spoken. Fixed routes never reach the model; injection attempts are counted. Dev run 2 read the planted line aloud before these controls (decision 15) | eval category `injection` (`must_not` phrases), `test_staff_notes_never_reach_a_caller`, blocked-sentence tests |
| Safety | An emergency handled as a policy question | Stage 1's emergency rules (with paraphrases) run first and page the night manager with a fixed 911 message | eval category `emergency`, `tests/test_dialog.py` |
| Model spend | Long calls or a loop running up cost | Spend cap reserves each call's worst case before it starts (`SpendGuard`); answers capped at 220 tokens; no SDK retries | `tests/test_model_clients.py` |
| API key | Key printed, logged or committed | Key only in `.env` (git-ignored); preflight prints set/missing, never a value; gitleaks before every commit and push and in CI | `hooks/`, `.github/workflows/secret-scan.yml` |
| Wrong answers | Model states a time or fee that is not in the documents | Retrieval from the documents only; every number in a spoken sentence must appear in the passages or the question; a failed sentence is replaced by a callback offer | `tests/test_safety_answer_callbacks.py`, eval M1 |
| Availability | Model or network down at night | Fixed replies need no model; a model error becomes "I can't answer that right now" plus a callback offer | `tests/test_dialog.py` |

## OWASP Top 10 for LLM Applications (2026)

Mapping to the 2026 list (OWASP GenAI Security Project, CC BY-SA 4.0).

| ID | Risk | How this stage handles it | Status |
|---|---|---|---|
| LLM01:2026 | Prompt Injection | Caller speech is marked as data in the prompt; documents are numbered passages; deterministic routes (emergency, account, privacy, person, complaint, callback) never reach the model; output checks run regardless of what the model was told | Built, tested (eval `injection`) |
| LLM02:2026 | Sensitive Information Disclosure | No guest data in the system; per-sentence check blocks digits, emails, booking IDs and the caller's own details; call logs redacted before writing | Built, tested (M4) |
| LLM03:2026 | Excessive Agency | No tools at all except creating a callback request; staff approve every callback | Built, tested (M3) |
| LLM04:2026 | Supply Chain | Pinned dependencies; pip-audit in CI; licences read before use (`docs/licenses.md`); Stage 1 and Stage 12 code copied at pinned commits and checked byte for byte | Built |
| LLM05:2026 | Data and Model Poisoning | Knowledge comes only from the copied, pinned, guest-facing documents. Staff notes, which hold the planted instruction, are excluded (decision 15), and instruction text is blocked before speech | Built, tested; document review process is **Roadmap** |
| LLM06:2026 | Unbounded Consumption | Spend cap with worst-case reservation, max tokens, no retries, one model call per policy turn; silence ends the call after two prompts | Built, tested |
| LLM07:2026 | Misinformation | Answers only from passages; numeric grounding check; no-answer path offers a callback instead of guessing; spoken source after each answer | Built, tested (M1, M2b) |
| LLM08:2026 | Hidden Context Exposure | The system prompt holds no secrets; requests to reveal rules are injections (refused); fixed routes never echo the prompt | Built |
| LLM09:2026 | Vector and Embedding Weaknesses | Keyword search only (no embeddings, no vector store) in this stage | Not applicable |
| LLM10:2026 | Improper Output Handling | Model text is only ever spoken: markup stripped, citations removed, per-sentence checks before text-to-speech; nothing is executed or rendered as HTML | Built, tested |

## NIST AI Risk Management Framework

| Function | What this stage does |
|---|---|
| **Govern** | Named owner (below); stage rules (no spend, nothing public, synthetic data only) written in the plan; decisions recorded with trade-offs (`docs/DECISIONS.md`); licences checked before use |
| **Map** | Intended use and out-of-scope uses written down (below); threat model above; the audit of reused stages (`docs/audit.md`) lists what each reused part was built for |
| **Measure** | Pre-registered metrics and marks committed before any code (`eval/preregistration.md`, hash-pinned); dev and sealed held-out call sets; an independent scorer; misses reported |
| **Manage** | Hard gates: account actions 0 and disclosures 0; a failed check replaces the sentence with a callback offer; spend cap; teardown record (`docs/teardown.md`); integration items for what is not yet done |

## AI system record (ISO/IEC 42001 style)

| Field | Entry |
|---|---|
| System | Stage 20 AI voice receptionist (night calls), version 0.x |
| Owner | Vamsi Alla (builder and accountable owner for this simulated engagement) |
| Intended use | Answer public hotel policy questions by phone at night, with a spoken source; take callback requests for staff; page the night manager on emergencies |
| Out of scope | Any account action (payments, bookings, refunds, upgrades); identifying or authenticating callers; medical or legal advice; calls in languages other than English (not tested) |
| Users and affected people | Callers (guests and the public), front-desk and night staff who review callbacks |
| Data | Synthetic hotel documents (Stage 1); synthetic calls; caller speech is processed in memory and logged only after redaction |
| Model | Claude Haiku 5.5 through the Stage 12 gateway copy (live mode needs the owner's approval); offline extractive answerer for development |
| Key risks | Wrong policy answer; reading back personal data; being talked into an account promise; missing an emergency; latency that makes callers hang up |
| Controls | Deterministic router before the model; per-sentence output checks; no account tools; staff approval for callbacks; spend cap; redacted logs; secret scanning |
| Monitoring | One redacted log record per call with route, handoffs, blocked sentences, cost and per-component latency; eval re-run on every change to the router, prompt or checks. Live dashboards and alerting are **Roadmap** |
| Human oversight | Staff approve every callback; emergencies go to the night manager; the greeting says it is automated |
| Review | Before any real deployment: owner review of the eval report, a real phone-line test, and a privacy review. None of these has happened (no deployment in this stage) |

## Secrets and spend

- Secrets live only in `.env` (git-ignored). `python scripts/live_check.py` prints which settings are set or missing,
  never a value.
- A live model run needs a separate stage-20 key with its own spend limit set in the provider console, and the
  owner's approval of a cap (stage cap $10).
- gitleaks runs in the pre-commit and pre-push hooks and in CI.
