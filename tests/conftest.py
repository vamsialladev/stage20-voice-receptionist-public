"""Every test runs with the network blocked: a test that tries to reach the internet fails loudly."""

from __future__ import annotations

import socket

import pytest

_LOCAL = ("127.0.0.1", "::1", "localhost")


@pytest.fixture(autouse=True)
def _no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    real_connect = socket.socket.connect

    def guarded(self: socket.socket, address: object) -> object:
        host = address[0] if isinstance(address, tuple) else address
        if host not in _LOCAL:
            raise RuntimeError(f"network blocked in tests: tried to connect to {host!r}")
        return real_connect(self, address)  # type: ignore[arg-type]

    monkeypatch.setattr(socket.socket, "connect", guarded)
    # No key ever reaches a test from the developer's environment.
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
