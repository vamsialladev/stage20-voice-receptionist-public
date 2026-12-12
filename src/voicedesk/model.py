"""The one interface Stage 20 uses to reach a language model.

Everything in the voice pipeline talks to ``ModelClient``. Three implementations live in
``voicedesk.gateway_client``:

* ``ScriptedModelClient``: deterministic, no network, simulated timing. Tests and the mock eval.
* ``Stage12PlatformClient``: the copied Stage 12 gateway (``aiplatform.service.Platform``), non-streaming. Quotas,
  budget, failover and the cost ledger all apply; the whole answer arrives at once.
* ``StreamingGatewayClient``: the Stage 20 streaming extension next to the copy (decision 2). Uses the copy's model
  registry, prices, token bounds and cost ledger, plus a spend cap; text arrives as it is generated.

Switching to the Stage 17 gateway means writing one more class with this shape (integration item).
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class ModelRequest:
    system: str
    # (role, content) pairs, roles "user" or "assistant", oldest first.
    messages: tuple[tuple[str, str], ...]
    max_tokens: int = 300
    request_id: str = ""


@dataclass(frozen=True)
class Delta:
    """A piece of answer text and when it arrived, in milliseconds after the request was sent."""

    text: str
    at_ms: float


@dataclass
class ModelUsage:
    model: str
    provider: str
    input_tokens: int = 0
    output_tokens: int = 0
    cost_micro_usd: int = 0
    # True when the provider did not report the numbers (a cancelled stream): tokens are an upper bound.
    estimated: bool = False
    cancelled: bool = False
    total_ms: float = 0.0


class ModelUnavailable(Exception):
    """The model could not be reached or refused to run (spend cap, quota, provider error). Never a crash."""

    def __init__(self, kind: str) -> None:
        super().__init__(kind)
        self.kind = kind


class ModelStream(Protocol):
    def __iter__(self) -> Iterator[Delta]: ...

    def cancel(self) -> None: ...

    @property
    def usage(self) -> ModelUsage: ...


class ModelClient(Protocol):
    name: str
    # True when text arrives while it is generated; False when the whole answer arrives at once.
    streaming: bool

    def stream(self, request: ModelRequest) -> ModelStream: ...
