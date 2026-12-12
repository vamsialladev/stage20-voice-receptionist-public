"""Live model settings: a preflight that never prints a value, and the streaming client wired to the real provider.

    python -m voicedesk.live      # prints set / missing / invalid per setting, nothing else

Settings come from the process environment first, then `.env` in the repository root (git-ignored). The key is a
separate stage-20 key with its own spend limit in the provider console (stage rule); the owner puts it there.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from aiplatform.live import Finding, parse_env, ready, render
from voicedesk.gateway_client import AnthropicStreamProvider, SpendGuard, StreamingGatewayClient, make_anthropic_client

ROOT = Path(__file__).resolve().parents[2]
ENV_FILE = ROOT / ".env"
MODE = "S20_MODEL_MODE"
CAP = "S20_SPEND_CAP_USD"
KEY = "ANTHROPIC_API_KEY"
KEY_PREFIX = "sk-ant-"
# The stage cap. A run's own cap may be lower; never higher.
STAGE_CAP_USD = 10.0


def settings(environ: Mapping[str, str] | None = None, env_file: Path = ENV_FILE) -> dict[str, str]:
    environ = os.environ if environ is None else environ
    merged = parse_env(env_file.read_text(encoding="utf-8")) if env_file.is_file() else {}
    merged.update({name: value for name, value in environ.items() if value != ""})
    return merged


def cap_micro_usd(value: str | None) -> int:
    if value is None or not value.strip():
        raise ValueError("no spend without a cap")
    cap = float(value)
    if not 0 < cap <= STAGE_CAP_USD:
        raise ValueError(f"the cap must be above 0 and at most the stage cap ${STAGE_CAP_USD:.2f}")
    return round(cap * 1_000_000)


def preflight(env: Mapping[str, str]) -> list[Finding]:
    """Status per setting. A note never contains a value."""
    findings = []
    mode = env.get(MODE, "")
    findings.append(
        Finding(MODE, "set")
        if mode == "live"
        else Finding(MODE, "missing" if not mode else "invalid", "must be 'live' for a real-model run")
    )
    try:
        cap_micro_usd(env.get(CAP))
    except ValueError as exc:
        findings.append(Finding(CAP, "missing" if not env.get(CAP, "").strip() else "invalid", str(exc)))
    else:
        findings.append(Finding(CAP, "set"))
    key = env.get(KEY, "")
    if not key:
        findings.append(Finding(KEY, "missing", "the owner adds the stage-20 key to .env; never paste it into a chat"))
    elif not key.startswith(KEY_PREFIX) or len(key) < 20 or any(ch.isspace() for ch in key):
        findings.append(Finding(KEY, "invalid", "does not look like a provider key"))
    else:
        findings.append(Finding(KEY, "set"))
    return findings


def build_live_client(env: Mapping[str, str], client: Any = None) -> StreamingGatewayClient:
    """Refuses unless every setting is set. ``client`` lets tests inject a fake SDK client."""
    findings = preflight(env)
    if not ready(findings):
        raise RuntimeError("live preflight failed:\n" + render(findings))
    sdk = client if client is not None else make_anthropic_client(env[KEY])
    return StreamingGatewayClient(AnthropicStreamProvider(sdk), SpendGuard(cap_micro_usd(env[CAP])))


def main() -> int:
    findings = preflight(settings())
    print(render(findings))
    return 0 if ready(findings) else 1


if __name__ == "__main__":
    sys.exit(main())
