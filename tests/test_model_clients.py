from __future__ import annotations

import socket
from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any

import anthropic
import httpx
import pytest

from aiplatform.clock import ManualClock
from aiplatform.cost import cost_micro_usd
from aiplatform.tokens import upper_bound_all
from voicedesk import live
from voicedesk.gateway_client import (
    AnthropicStreamProvider,
    ScriptedModelClient,
    SpendGuard,
    Stage12PlatformClient,
    StreamingGatewayClient,
    build_mock_platform,
    load_spec,
)
from voicedesk.model import ModelRequest, ModelUnavailable

REQUEST = ModelRequest(system="Answer briefly.", messages=(("user", "When is check-out?"),), max_tokens=100)


def test_network_is_blocked_in_tests() -> None:
    with pytest.raises(RuntimeError, match="network blocked"):
        socket.create_connection(("example.com", 80), timeout=1)


# --- scripted ---------------------------------------------------------------------------------------------------


def test_scripted_streams_words_with_simulated_timing() -> None:
    client = ScriptedModelClient(lambda r: "Check-out is at 11 AM.", first_token_ms=300, ms_per_token=10)
    stream = client.stream(REQUEST)
    deltas = list(stream)
    assert "".join(d.text for d in deltas) == "Check-out is at 11 AM."
    assert [d.at_ms for d in deltas] == [300, 310, 320, 330, 340]
    spec = load_spec()
    assert stream.usage.cost_micro_usd == cost_micro_usd(spec, stream.usage.input_tokens, 0, 5)
    assert stream.usage.output_tokens == 5 and not stream.usage.cancelled


def test_scripted_cancel_counts_only_what_was_delivered() -> None:
    stream = ScriptedModelClient(lambda r: "one two three four five").stream(REQUEST)
    got = []
    for delta in stream:
        got.append(delta.text)
        if len(got) == 2:
            stream.cancel()
    assert got == ["one ", "two "]
    assert stream.usage.cancelled and stream.usage.output_tokens == 2


# --- Stage 12 platform (non-streaming, unchanged copy) ------------------------------------------------------------


def test_platform_client_goes_through_the_gateway_and_its_ledger() -> None:
    clock = ManualClock(1_780_000_000.0)
    platform, tenant = build_mock_platform(lambda text: "Check-out is at 11 AM.", clock)
    client = Stage12PlatformClient(platform, tenant)
    stream = client.stream(REQUEST)
    deltas = list(stream)
    assert len(deltas) == 1 and deltas[0].text == "Check-out is at 11 AM."
    assert not client.streaming
    assert stream.usage.cost_micro_usd > 0
    assert platform.ledger.total_micro_usd() == stream.usage.cost_micro_usd


def test_platform_client_refuses_past_the_budget() -> None:
    clock = ManualClock(1_780_000_000.0)
    platform, tenant = build_mock_platform(lambda text: "x", clock, budget_micro_usd=1)
    with pytest.raises(ModelUnavailable):
        Stage12PlatformClient(platform, tenant).stream(REQUEST)


# --- streaming extension with a fake SDK ----------------------------------------------------------------------------


class FakeStream:
    def __init__(self, pieces: list[str], usage: tuple[int, int], fail_after: int | None = None) -> None:
        self.pieces = pieces
        self.usage = usage
        self.fail_after = fail_after
        self.closed = False

    @property
    def text_stream(self) -> Iterator[str]:
        for i, piece in enumerate(self.pieces):
            if self.fail_after is not None and i == self.fail_after:
                request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
                raise anthropic.APIConnectionError(request=request)
            yield piece

    def get_final_message(self) -> Any:
        return SimpleNamespace(usage=SimpleNamespace(input_tokens=self.usage[0], output_tokens=self.usage[1]))


class FakeManager:
    def __init__(self, stream: FakeStream) -> None:
        self.stream = stream

    def __enter__(self) -> FakeStream:
        return self.stream

    def __exit__(self, *args: object) -> None:
        self.stream.closed = True


class FakeSDK:
    def __init__(self, stream: FakeStream) -> None:
        self.stream_obj = stream
        self.kwargs: dict[str, Any] = {}
        self.messages = self

    def stream(self, **kwargs: Any) -> FakeManager:
        self.kwargs = kwargs
        return FakeManager(self.stream_obj)


class Tick:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        self.t += 0.1
        return self.t


def _client(sdk: FakeSDK, cap: int = 1_000_000) -> StreamingGatewayClient:
    return StreamingGatewayClient(AnthropicStreamProvider(sdk), SpendGuard(cap), timer=Tick())


def test_streaming_client_yields_pieces_and_records_reported_usage() -> None:
    sdk = FakeSDK(FakeStream(["Check-out ", "is at ", "11 AM."], usage=(120, 9)))
    client = _client(sdk)
    stream = client.stream(REQUEST)
    deltas = list(stream)
    assert [d.text for d in deltas] == ["Check-out ", "is at ", "11 AM."]
    assert deltas[0].at_ms < deltas[1].at_ms < deltas[2].at_ms
    assert stream.usage.input_tokens == 120 and stream.usage.output_tokens == 9 and not stream.usage.estimated
    assert client.guard.spent_micro_usd() == cost_micro_usd(load_spec(), 120, 0, 9)
    # Same request options as the Stage 12 provider: thinking off, effort low, system separate.
    assert sdk.kwargs["thinking"] == {"type": "disabled"}
    assert sdk.kwargs["output_config"] == {"effort": "low"}
    assert sdk.kwargs["system"] == "Answer briefly." and sdk.kwargs["model"] == "claude-haiku-5-5"
    assert sdk.stream_obj.closed


def test_cancelled_stream_is_charged_an_upper_bound_and_closed() -> None:
    sdk = FakeSDK(FakeStream(["a ", "b ", "c ", "d "], usage=(50, 4)))
    client = _client(sdk)
    stream = client.stream(REQUEST)
    for _ in stream:
        stream.cancel()
    usage = stream.usage
    assert usage.cancelled and usage.estimated
    assert usage.input_tokens == upper_bound_all([REQUEST.system, "When is check-out?"])
    assert usage.output_tokens >= 1
    assert client.guard.spent_micro_usd() == usage.cost_micro_usd > 0
    assert sdk.stream_obj.closed


def test_spend_cap_refuses_before_any_call() -> None:
    sdk = FakeSDK(FakeStream(["x"], usage=(1, 1)))
    client = _client(sdk, cap=1)
    with pytest.raises(ModelUnavailable) as err:
        client.stream(REQUEST)
    assert err.value.kind == "spend_cap"
    assert sdk.kwargs == {}


def test_spend_cap_counts_reservations_of_open_streams() -> None:
    spec = load_spec()
    worst = cost_micro_usd(spec, upper_bound_all([REQUEST.system, "When is check-out?"]), 0, REQUEST.max_tokens)
    client = _client(FakeSDK(FakeStream(["x"], usage=(1, 1))), cap=worst + worst // 2)
    client.stream(REQUEST)  # open, not consumed: its worst case stays reserved
    with pytest.raises(ModelUnavailable):
        client.stream(REQUEST)


def test_provider_failure_mid_stream_is_a_model_unavailable_and_still_charged() -> None:
    sdk = FakeSDK(FakeStream(["a ", "b ", "c "], usage=(1, 1), fail_after=1))
    client = _client(sdk)
    stream = client.stream(REQUEST)
    got = []
    with pytest.raises(ModelUnavailable) as err:
        for delta in stream:
            got.append(delta.text)
    assert err.value.kind == "unavailable" and got == ["a "]
    assert stream.usage.estimated and client.guard.spent_micro_usd() > 0


def test_unknown_model_never_reaches_the_sdk_and_releases_its_reservation() -> None:
    sdk = FakeSDK(FakeStream(["x"], usage=(1, 1)))
    spec = load_spec()
    bogus = type(spec)(**{**spec.__dict__, "id": "not-a-model"})
    client = StreamingGatewayClient(AnthropicStreamProvider(sdk), SpendGuard(1_000_000), spec=bogus)
    with pytest.raises(ModelUnavailable):
        client.stream(REQUEST)
    assert sdk.kwargs == {} and client.guard.spent_micro_usd() == 0
    client.guard.reserve(1_000_000)  # nothing left reserved


def test_spend_guard_needs_a_positive_cap() -> None:
    with pytest.raises(ValueError):
        SpendGuard(0)


# --- live settings ----------------------------------------------------------------------------------------------

FAKE_KEY = "sk-ant-" + "x" * 30


def test_preflight_reports_status_and_never_the_value() -> None:
    findings = live.preflight({live.MODE: "live", live.CAP: "2", live.KEY: FAKE_KEY})
    assert live.ready(findings)
    assert FAKE_KEY not in live.render(findings)


@pytest.mark.parametrize(
    ("env", "name", "status"),
    [
        ({}, live.MODE, "missing"),
        ({live.MODE: "mock"}, live.MODE, "invalid"),
        ({}, live.CAP, "missing"),
        ({live.CAP: "11"}, live.CAP, "invalid"),
        ({live.CAP: "0"}, live.CAP, "invalid"),
        ({}, live.KEY, "missing"),
        ({live.KEY: "not a key"}, live.KEY, "invalid"),
    ],
)
def test_preflight_findings(env: dict[str, str], name: str, status: str) -> None:
    found = {f.name: f.status for f in live.preflight(env)}
    assert found[name] == status


def test_build_live_client_refuses_without_settings() -> None:
    with pytest.raises(RuntimeError, match="preflight failed"):
        live.build_live_client({})


def test_build_live_client_with_injected_sdk() -> None:
    env = {live.MODE: "live", live.CAP: "2", live.KEY: FAKE_KEY}
    client = live.build_live_client(env, client=FakeSDK(FakeStream(["ok"], usage=(1, 1))))
    assert client.guard.cap_micro_usd == 2_000_000


def test_settings_prefers_environment_over_env_file(tmp_path: Any) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(f"{live.CAP}=1\n{live.MODE}=live\n", encoding="utf-8")
    merged = live.settings({live.CAP: "3"}, env_file)
    assert merged[live.CAP] == "3" and merged[live.MODE] == "live"


def test_main_prints_status_only(capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(live, "settings", lambda: {live.KEY: FAKE_KEY})
    assert live.main() == 1
    out = capsys.readouterr().out
    assert FAKE_KEY not in out and "ANTHROPIC_API_KEY: set" in out
