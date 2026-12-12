# Contributing

Stage 20 of a simulated client engagement (synthetic data only).

## Workflow

- One branch and one pull request per part; merge only when CI is green.
- Conventional Commits: `feat(audio): ...`, `fix(router): ...`, `test(eval): ...`, `docs: ...`.
- Run before every push:

```powershell
.venv\Scripts\ruff check .
```

```powershell
.venv\Scripts\ruff format --check .
```

```powershell
.venv\Scripts\python -m pytest
```

```powershell
.venv\Scripts\python scripts\check_pins.py
```

- The git hooks (`git config core.hooksPath hooks`) run gitleaks before every commit and push (Docker needed).

## Rules that keep the numbers honest

- `eval/preregistration.md` is pinned by hash. Changing a mark needs a new registration file that says what
  changed and why.
- The sealed call set lives outside the repository; only its hash is here. It is scored once.
- Never tune on the sealed set. Tune on `eval/calls_dev.toml`.
- Copied code (`src/aiplatform`, `src/voicedesk/policy`) changes only through `scripts/sync_sources.py`.

## How to extend

- **New call:** add a `[[call]]` to `eval/calls_dev.toml` (format in `eval/cases.py`), then run
  `python -m eval.run_eval --set eval/calls_dev.toml`.
- **New fixed reply:** add it in `src/voicedesk/dialog.py`; it is pre-synthesized automatically
  (`tts.fixed_texts`), and `tests/test_eval.py` checks it never trips the action or personal-data patterns.
- **New model back end:** implement `ModelClient` (`src/voicedesk/model.py`); see `gateway_client.py`.
- **New speech engine:** implement `SpeechToText` or `TextToSpeech` (`stt.py`, `tts.py`).
