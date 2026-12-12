"""Model clients behind ``voicedesk.model.ModelClient``, all built on the unchanged Stage 12 gateway copy.

No test reaches the network: the Anthropic SDK client is always injected, and the tests inject a fake.
"""

from __future__ import annotations

import re
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol, cast

import anthropic

from aiplatform.clock import Clock
from aiplatform.cost import CostLedger, LedgerEntry, cost_micro_usd, worst_case_micro_usd
from aiplatform.errors import GatewayError
from aiplatform.providers.anthropic_live import MODEL_OPTIONS, error_kind
from aiplatform.providers.base import Message
from aiplatform.providers.mock import MockModel, MockProvider
from aiplatform.registry import ModelSpec, load_registry
from aiplatform.service import ChatRequest, Platform
from aiplatform.tenants import Tenant, TenantDirectory
from aiplatform.tokens import count_all, count_tokens, upper_bound_all
from voicedesk.model import Delta, ModelRequest, ModelUnavailable, ModelUsage

ROOT = Path(__file__).resolve().parents[2]
STAGE12_MODELS = ROOT / "config" / "stage12" / "models.live.toml"
VOICE_MODEL = "claude-haiku-5-5"
TEAM = "voice"
TENANT_ID = "voice-receptionist"
PROMPT_VERSION = "s20-voice-v1"
# A cancelled stream may have generated a little more than was delivered before the connection closed.
CANCEL_MARGIN_TOKENS = 20
WORDS = re.compile(r"\S+\s*")


def load_spec(model_id: str = VOICE_MODEL, path: Path = STAGE12_MODELS) -> ModelSpec:
    return load_registry(path).model(model_id)


def input_texts(request: ModelRequest) -> list[str]:
    return [request.system, *(content for _, content in request.messages)]


class SpendGuard:
    """No spend without a cap: every call reserves its worst case first and is refused if the cap would be passed."""

    def __init__(self, cap_micro_usd: int, ledger: CostLedger | None = None) -> None:
        if cap_micro_usd <= 0:
            raise ValueError("a spend cap must be greater than zero")
        self.cap_micro_usd = cap_micro_usd
        self.ledger = ledger if ledger is not None else CostLedger()
        self._lock = threading.Lock()
        self._reserved = 0

    def spent_micro_usd(self) -> int:
        return self.ledger.total_micro_usd()

    def reserve(self, micro_usd: int) -> None:
        with self._lock:
            if self.spent_micro_usd() + self._reserved + micro_usd > self.cap_micro_usd:
                raise ModelUnavailable("spend_cap")
            self._reserved += micro_usd

    def settle(self, reserved: int, entry: LedgerEntry) -> None:
        with self._lock:
            self._reserved -= reserved
            self.ledger.record(entry)


def _entry(request: ModelRequest, spec: ModelSpec, usage: ModelUsage) -> LedgerEntry:
    return LedgerEntry(
        request_id=request.request_id or "-",
        tenant=TENANT_ID,
        team=TEAM,
        provider=spec.provider,
        model=spec.id,
        input_tokens=usage.input_tokens,
        cached_input_tokens=0,
        output_tokens=usage.output_tokens,
        micro_usd=usage.cost_micro_usd,
    )


@dataclass
class ListStream:
    """A stream whose pieces are known in advance (scripted model, non-streaming gateway)."""

    deltas: list[Delta]
    final: ModelUsage
    spec: ModelSpec | None = None
    _cancelled: bool = False
    _delivered: list[str] = field(default_factory=list)

    def __iter__(self) -> Iterator[Delta]:
        for delta in self.deltas:
            if self._cancelled:
                break
            self._delivered.append(delta.text)
            yield delta

    def cancel(self) -> None:
        self._cancelled = True

    @property
    def usage(self) -> ModelUsage:
        if not self._cancelled:
            return self.final
        # Cancelled: only what was delivered is counted as output (the scripted model generates nothing more).
        output = count_tokens("".join(self._delivered))
        cost = cost_micro_usd(self.spec, self.final.input_tokens, 0, output) if self.spec else 0
        return ModelUsage(
            model=self.final.model,
            provider=self.final.provider,
            input_tokens=self.final.input_tokens,
            output_tokens=output,
            cost_micro_usd=cost,
            cancelled=True,
            total_ms=self.final.total_ms,
        )


class ScriptedModelClient:
    """Deterministic model for tests and the mock eval. Simulated timing; nothing sleeps.

    Costs are what the same token counts would cost on the Stage 12 price of ``VOICE_MODEL``, counted with the
    gateway's mock tokenizer (words). They are labelled mock estimates wherever they are reported.
    """

    name = "scripted"
    streaming = True

    def __init__(
        self,
        answer: Callable[[ModelRequest], str],
        spec: ModelSpec | None = None,
        first_token_ms: float = 400.0,
        ms_per_token: float = 15.0,
    ) -> None:
        self._answer = answer
        self.spec = spec if spec is not None else load_spec()
        self.first_token_ms = first_token_ms
        self.ms_per_token = ms_per_token
        self.calls = 0

    def stream(self, request: ModelRequest) -> ListStream:
        self.calls += 1
        text = self._answer(request)
        words = WORDS.findall(text)
        deltas = [Delta(word, self.first_token_ms + i * self.ms_per_token) for i, word in enumerate(words)]
        tokens_in, tokens_out = count_all(input_texts(request)), count_tokens(text)
        final = ModelUsage(
            model=self.spec.id,
            provider="scripted",
            input_tokens=tokens_in,
            output_tokens=tokens_out,
            cost_micro_usd=cost_micro_usd(self.spec, tokens_in, 0, tokens_out),
            total_ms=deltas[-1].at_ms if deltas else self.first_token_ms,
        )
        return ListStream(deltas, final, self.spec)


class Stage12PlatformClient:
    """The copied Stage 12 gateway, unchanged: tenant quotas, monthly budget, failover and the cost ledger apply.

    Not streaming. The whole answer arrives at once, so the first spoken word waits for the whole answer. Kept so
    the effect of streaming is measured, not assumed.
    """

    name = "stage12-platform"
    streaming = False

    def __init__(
        self,
        platform: Platform,
        tenant: Tenant,
        alias: str = VOICE_MODEL,
        timer: Callable[[], float] = time.perf_counter,
    ) -> None:
        self.platform = platform
        self.tenant = tenant
        self.alias = alias
        self._timer = timer

    def stream(self, request: ModelRequest) -> ListStream:
        messages = (Message("system", request.system), *(Message(role, text) for role, text in request.messages))
        started = self._timer()
        try:
            result = self.platform.chat(
                self.tenant,
                ChatRequest(
                    model=self.alias,
                    messages=messages,
                    max_tokens=request.max_tokens,
                    prompt_version=PROMPT_VERSION,
                    request_id=request.request_id or None,
                ),
            )
        except GatewayError as exc:
            raise ModelUnavailable(exc.code) from exc
        elapsed = (self._timer() - started) * 1000.0
        usage = ModelUsage(
            model=result.model,
            provider=result.provider,
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
            cost_micro_usd=result.cost_micro_usd,
            total_ms=elapsed,
        )
        return ListStream([Delta(result.content, elapsed)], usage)


def voice_tenant(budget_micro_usd: int, model: str = VOICE_MODEL) -> Tenant:
    return Tenant(
        id=TENANT_ID,
        team=TEAM,
        key_hashes=(),
        requests_per_minute=600,
        tokens_per_day=5_000_000,
        budget_month_micro_usd=budget_micro_usd,
        allowed_models=frozenset({model}),
    )


def build_mock_platform(
    answer_last_user: Callable[[str], str], clock: Clock, budget_micro_usd: int = 1_000_000
) -> tuple[Platform, Tenant]:
    """The Stage 12 gateway with its own mock provider standing in for the real one (same registry and prices)."""
    registry = load_registry(STAGE12_MODELS)
    provider = MockProvider(
        "anthropic", {VOICE_MODEL: MockModel(fn=answer_last_user, base_latency_ms=600.0, jitter_ms=0.0)}, clock
    )
    tenant = voice_tenant(budget_micro_usd)
    platform = Platform(
        TenantDirectory([tenant]),
        registry,
        {"anthropic": provider},
        clock,
        platform_cap_micro_usd=budget_micro_usd,
        estimate_tokens=upper_bound_all,
    )
    return platform, tenant


# --- The streaming extension (decision 2) -----------------------------------------------------------------------


class ProviderStream(Protocol):
    def __iter__(self) -> Iterator[str]: ...

    def close(self) -> None: ...

    def final_usage(self) -> tuple[int, int] | None:
        """(input tokens, output tokens) once the provider has reported them; None if the stream was cut short."""
        ...


class StreamProvider(Protocol):
    def open(self, model: str, system: str, turns: list[dict[str, str]], max_tokens: int) -> ProviderStream: ...


class _AnthropicProviderStream:
    def __init__(self, manager: Any) -> None:
        self._manager = manager
        self._stream: Any = None
        self._final: tuple[int, int] | None = None

    def __iter__(self) -> Iterator[str]:
        try:
            self._stream = self._manager.__enter__()
            yield from self._stream.text_stream
            message = self._stream.get_final_message()
            usage = message.usage
            cache_read = getattr(usage, "cache_read_input_tokens", 0) or 0
            cache_write = getattr(usage, "cache_creation_input_tokens", 0) or 0
            self._final = (int(usage.input_tokens) + int(cache_read) + int(cache_write), int(usage.output_tokens))
        except anthropic.APIError as exc:
            raise ModelUnavailable(error_kind(exc)) from exc
        finally:
            self.close()

    def close(self) -> None:
        if self._stream is not None:
            self._manager.__exit__(None, None, None)
            self._stream = None

    def final_usage(self) -> tuple[int, int] | None:
        return self._final


class AnthropicStreamProvider:
    """Anthropic's streaming Messages API. Same request options as Stage 12's provider (thinking off, effort low)."""

    def __init__(self, client: Any) -> None:
        self._client = client

    def open(self, model: str, system: str, turns: list[dict[str, str]], max_tokens: int) -> ProviderStream:
        if model not in MODEL_OPTIONS:
            raise ModelUnavailable("bad_request")
        kwargs: dict[str, Any] = {"model": model, "max_tokens": max_tokens, "messages": turns, **MODEL_OPTIONS[model]}
        if system:
            kwargs["system"] = system
        return _AnthropicProviderStream(self._client.messages.stream(**kwargs))


def make_anthropic_client(api_key: str) -> Any:
    """The real SDK client. No silent SDK retries (a retry could bill twice); a short timeout suits a phone call."""
    return cast(Any, anthropic.Anthropic(api_key=api_key, timeout=15.0, max_retries=0))


class _GatewayStream:
    def __init__(
        self,
        client: StreamingGatewayClient,
        request: ModelRequest,
        provider_stream: ProviderStream,
        reserved: int,
        started: float,
    ) -> None:
        self._client = client
        self._request = request
        self._provider_stream = provider_stream
        self._reserved = reserved
        self._started = started
        self._cancelled = False
        self._delivered: list[str] = []
        self._usage: ModelUsage | None = None

    def __iter__(self) -> Iterator[Delta]:
        try:
            for text in self._provider_stream:
                if self._cancelled:
                    break
                self._delivered.append(text)
                yield Delta(text, (self._client.timer() - self._started) * 1000.0)
        finally:
            self._provider_stream.close()
            self._settle()

    def cancel(self) -> None:
        self._cancelled = True

    def _settle(self) -> ModelUsage:
        if self._usage is not None:
            return self._usage
        spec = self._client.spec
        final = None if self._cancelled else self._provider_stream.final_usage()
        if final is not None:
            tokens_in, tokens_out = final
            estimated = False
        else:
            # Cut short: the provider never reported usage. Count an upper bound, never less than delivered.
            tokens_in = upper_bound_all(input_texts(self._request))
            tokens_out = min(
                self._request.max_tokens, upper_bound_all(["".join(self._delivered)]) + CANCEL_MARGIN_TOKENS
            )
            estimated = True
        usage = ModelUsage(
            model=spec.id,
            provider=spec.provider,
            input_tokens=tokens_in,
            output_tokens=tokens_out,
            cost_micro_usd=cost_micro_usd(spec, tokens_in, 0, tokens_out),
            estimated=estimated,
            cancelled=self._cancelled,
            total_ms=(self._client.timer() - self._started) * 1000.0,
        )
        self._usage = usage
        self._client.guard.settle(self._reserved, _entry(self._request, spec, usage))
        return usage

    @property
    def usage(self) -> ModelUsage:
        return self._settle()


class StreamingGatewayClient:
    """Streaming next to the unchanged Stage 12 copy: its registry, prices, token bound and ledger, plus a cap.

    What it does not apply (recorded in docs/DECISIONS.md, decision 2): Stage 12 tenant quotas and its whole-answer
    output guardrail. Stage 20 checks every sentence itself before it is spoken (``voicedesk.safety``).
    """

    name = "stage12-streaming"
    streaming = True

    def __init__(
        self,
        provider: StreamProvider,
        guard: SpendGuard,
        spec: ModelSpec | None = None,
        timer: Callable[[], float] = time.perf_counter,
    ) -> None:
        self.provider = provider
        self.guard = guard
        self.spec = spec if spec is not None else load_spec()
        self.timer = timer

    def stream(self, request: ModelRequest) -> _GatewayStream:
        worst = worst_case_micro_usd([self.spec], upper_bound_all(input_texts(request)), request.max_tokens)
        self.guard.reserve(worst)
        turns = [{"role": role, "content": content} for role, content in request.messages]
        started = self.timer()
        try:
            provider_stream = self.provider.open(self.spec.id, request.system, turns, request.max_tokens)
        except BaseException:
            self.guard.settle(worst, _entry(request, self.spec, ModelUsage(self.spec.id, self.spec.provider)))
            raise
        return _GatewayStream(self, request, provider_stream, worst, started)
