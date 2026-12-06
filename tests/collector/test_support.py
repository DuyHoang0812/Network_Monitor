import logging

import pytest

from network_monitor.agent.collector._support import rate


@pytest.mark.parametrize("elapsed", [0, -1, float("nan"), float("inf"), -float("inf")])
def test_invalid_elapsed(elapsed):
    assert rate(200, 100, elapsed) is None


@pytest.mark.parametrize(
    "current,previous,elapsed,expected",
    [(200, 100, 2, 50), (0, 100, 1, None), (1, None, 1, None), (100, 100, 1, 0)],
)
def test_rate(current, previous, elapsed, expected):
    assert rate(current, previous, elapsed) == expected


def test_diagnostic_throttle_recovery(diagnostics, clock, caplog):
    with caplog.at_level(logging.WARNING):
        for _ in range(20):
            diagnostics.report("disk", "same failure")
        assert len(caplog.records) == 1
        assert len(diagnostics._last_log) == 1
        diagnostics.begin()
        assert diagnostics.errors == {}
        clock.now += 61
        diagnostics.report("disk", "again")
        assert len(caplog.records) == 2
        assert diagnostics.attempt("ok", lambda: 42, None) == 42
