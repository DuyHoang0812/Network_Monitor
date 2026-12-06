from collections import namedtuple
from types import SimpleNamespace as NS

import pytest

from network_monitor.agent.collector.cpu import CPUCollector

Times = namedtuple("Times", "user nice system idle iowait guest guest_nice")


def test_cpu_baseline_guest_and_topology(monkeypatch, diagnostics):
    state = {"times": Times(10, 0, 10, 70, 10, 0, 0), "cores": 2}
    monkeypatch.setattr(
        "psutil.cpu_times",
        lambda percpu=False: (
            [state["times"]] * state["cores"] if percpu else state["times"]
        ),
    )
    monkeypatch.setattr("psutil.cpu_count", lambda logical=True: 2 if logical else None)
    monkeypatch.setattr("psutil.cpu_freq", lambda: NS(current=2200, min=0, max=3000))
    monkeypatch.setattr("psutil.getloadavg", lambda: (1.0, 2.0, 3.0))
    monkeypatch.setattr(
        "psutil.cpu_percent",
        lambda **kwargs: pytest.fail("blocking/shared CPU baseline"),
    )
    collector = CPUCollector(diagnostics)
    assert collector.collect().usage_percent is None
    state["times"] = Times(40, 0, 20, 120, 20, 10, 0)
    result = collector.collect()
    # Delta total excludes guest counted in user: 100 ticks, 40 busy ticks.
    assert result.usage_percent == pytest.approx(40.0)
    assert result.per_core_percent == pytest.approx([40.0] * 2)
    assert result.frequency_current_mhz == 2200 and result.frequency_min_mhz is None
    assert result.frequency_max_mhz == 3000
    assert result.physical_cores is None and result.logical_cores == 2
    assert (
        result.load_average_1m,
        result.load_average_5m,
        result.load_average_15m,
    ) == (1, 2, 3)
    state["cores"] = 1
    assert collector.collect().per_core_percent is None
    assert CPUCollector(diagnostics).collect().usage_percent is None
    state["times"] = Times(0, 0, 0, 0, 0, 0, 0)
    assert collector.collect().usage_percent is None


@pytest.mark.parametrize("freq", [None, NS(current=0, min=-1, max=0)])
def test_missing_frequency(monkeypatch, diagnostics, freq):
    monkeypatch.setattr(
        "psutil.cpu_times",
        lambda percpu=False: (
            [Times(1, 0, 0, 1, 0, 0, 0)] if percpu else Times(1, 0, 0, 1, 0, 0, 0)
        ),
    )
    monkeypatch.setattr("psutil.cpu_count", lambda logical=True: None)
    monkeypatch.setattr("psutil.cpu_freq", lambda: freq)
    monkeypatch.setattr(
        "psutil.getloadavg", lambda: (_ for _ in ()).throw(OSError("load unavailable"))
    )
    result = CPUCollector(diagnostics).collect()
    assert result.frequency_current_mhz is None
    assert result.load_average_1m is None
