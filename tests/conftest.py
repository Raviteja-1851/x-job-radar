"""Keep the suite offline. A test that opens a socket fails immediately."""

from __future__ import annotations

import socket

import pytest


@pytest.fixture(autouse=True)
def _block_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def blocked(*args: object, **kwargs: object) -> None:
        raise AssertionError("test tried to open a network connection")

    monkeypatch.setattr(socket, "create_connection", blocked)
