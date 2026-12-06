from types import SimpleNamespace

import pytest

from network_monitor.agent.collector._support import Diagnostics


@pytest.fixture
def diagnostics():
    return Diagnostics()


@pytest.fixture
def clock(monkeypatch):
    value = SimpleNamespace(now=100.0)
    monkeypatch.setattr("time.monotonic", lambda: value.now)
    return value
