# Teardown record

> Stage 20 rule: tear down any phone or streaming resources and show proof.

## Resources created in this stage

| Kind | Created? | Name | Torn down | Proof |
|---|---|---|---|---|
| Telephony account or phone number | No | none | n/a | Decision 1: calls are simulated; no provider account was opened |
| Cloud streaming or media service | No | none | n/a | All speech runs locally (faster-whisper, Kokoro) |
| Cloud hosting or database | No | none | n/a | Nothing deployed |
| Local server for the demo | Only while testing or recording, port 8720 (`s20-` prefix) | `scripts/console.py` | Stopped 2026-12-06 22:50 ET after the video-input check | `Get-NetTCPConnection -LocalPort 8720 -State Listen` printed nothing; its process (PID 22384) no longer exists (verification log row 18) |
| Containers | gitleaks hook runs a throwaway container per commit (`--rm`) | `ghcr.io/gitleaks/gitleaks:v8.30.1` | Removed automatically | `hooks/pre-commit` uses `docker run --rm` |
| Model API key | Not yet (needs the owner) | stage-20 key | Owner revokes it in the provider console when the stage ends | Integration item |

## Checks to run at the end of the stage

```powershell
docker ps -a --filter "name=s20-"
```

```powershell
Get-NetTCPConnection -LocalPort 8720 -State Listen -ErrorAction SilentlyContinue
```

Both should print nothing. Results are recorded in `docs/verification-log.md`.
