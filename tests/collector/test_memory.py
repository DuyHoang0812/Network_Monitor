from types import SimpleNamespace as NS

import pytest

from network_monitor.agent.collector.memory import MemoryCollector


@pytest.mark.parametrize("total", [0, 8192])
@pytest.mark.parametrize("optional", [True, False])
def test_memory_semantics(monkeypatch, diagnostics, total, optional):
    values = {
        "total": total,
        "used": 100,
        "available": 300,
        "free": 200,
        "percent": 12.5,
    }
    if optional:
        values.update(cached=400, buffers=50)
    monkeypatch.setattr("psutil.virtual_memory", lambda: NS(**values))
    monkeypatch.setattr(
        "psutil.swap_memory", lambda: NS(total=0, used=0, free=0, percent=0)
    )
    result = MemoryCollector(diagnostics).collect()
    assert result.ram.total_bytes == total
    assert result.ram.used_bytes == 100 and result.ram.available_bytes == 300
    assert result.ram.free_bytes == 200 and result.ram.usage_percent == 12.5
    assert result.ram.cached_bytes == (400 if optional else None)
    assert result.ram.buffers_bytes == (50 if optional else None)
    assert result.swap.total_bytes == 0 and result.swap.usage_percent == 0


def test_memory_failure_isolated(monkeypatch, diagnostics):
    def fail():
        raise PermissionError("denied")

    monkeypatch.setattr("psutil.virtual_memory", fail)
    monkeypatch.setattr("psutil.swap_memory", fail)
    result = MemoryCollector(diagnostics).collect()
    assert result.ram.total_bytes is None and result.swap.total_bytes is None
    assert set(diagnostics.errors) == {"memory.ram", "memory.swap"}
