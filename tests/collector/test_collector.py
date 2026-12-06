import threading
from unittest.mock import Mock

import pytest

from network_monitor.agent.collector import collector as module
from network_monitor.common.models import SystemMetricsSnapshot


@pytest.fixture
def collector(monkeypatch):
    defaults = SystemMetricsSnapshot("test", "Test", "2026-01-01T00:00:00+00:00")
    for name, cls in [
        ("system", "SystemCollector"),
        ("cpu", "CPUCollector"),
        ("memory", "MemoryCollector"),
        ("disk", "DiskCollector"),
        ("network", "NetworkCollector"),
        ("processes", "ProcessCollector"),
    ]:
        value = getattr(defaults, name)
        monkeypatch.setattr(
            module,
            cls,
            lambda diagnostics, value=value: Mock(collect=Mock(return_value=value)),
        )
    return module.SystemMetricsCollector("test", "Test", 1.0)


@pytest.mark.parametrize("interval", [0, -1, True, float("nan"), float("inf"), "1"])
def test_invalid_constructor(interval):
    with pytest.raises(ValueError):
        module.SystemMetricsCollector("id", "Name", interval)


@pytest.mark.parametrize(
    "id,name", [("", "Name"), (None, "Name"), ("id", " "), ("id", None)]
)
def test_invalid_identity(id, name):
    with pytest.raises(ValueError):
        module.SystemMetricsCollector(id, name)


def test_snapshot_component_errors_and_recovery(collector):
    collector.cpu.collect.side_effect = OSError("unavailable")
    collector.disk.collect.side_effect = PermissionError("denied")
    result = collector.collect()
    assert set(result.collection_errors) == {"cpu", "disk"}
    assert result.cpu.usage_percent is None and result.memory.ram.total_bytes is None
    collector.cpu.collect.side_effect = None
    collector.disk.collect.side_effect = None
    assert collector.collect().collection_errors == {}
    assert result.agent_id == "test" and result.agent_name == "Test"


def test_component_none_keeps_section_schema(collector):
    collector.cpu.collect.return_value = None
    result = collector.collect()
    assert result.cpu is not None
    assert result.cpu.usage_percent is None
    assert "cpu" in result.collection_errors


def test_run_deadlines_skip_overrun(collector, clock):
    deadlines = []

    class Stop:
        def __init__(self):
            self.stopped = False

        def wait(self, timeout):
            assert timeout > 0
            clock.now += timeout
            deadlines.append(clock.now)
            return self.stopped

        def is_set(self):
            return self.stopped

    stop = Stop()
    samples = []

    def callback(snapshot):
        samples.append(snapshot)
        if len(samples) == 1:
            clock.now += 2.4
        else:
            stop.stopped = True

    collector.run(callback, stop)
    assert len(samples) == 2
    assert deadlines[:2] == [101, 104]


def test_callback_error_releases_lock(collector, clock):
    class Stop:
        def wait(self, timeout):
            clock.now += timeout
            return False

        def is_set(self):
            return False

    def fail(snapshot):
        raise RuntimeError("callback failed")

    with pytest.raises(RuntimeError, match="callback failed"):
        collector.run(fail, Stop())
    assert not collector._run_lock.locked()
    collector._run_lock.acquire()
    try:
        with pytest.raises(RuntimeError, match="already running"):
            collector.run(fail, Stop())
    finally:
        collector._run_lock.release()


def test_pre_set_stop_event(collector):
    stop = threading.Event()
    stop.set()
    callback = Mock()
    collector.run(callback, stop)
    callback.assert_not_called()


def test_stop_during_collection_suppresses_callback(collector):
    stop = threading.Event()

    class Ready:
        def wait(self, timeout):
            return False

        def is_set(self):
            return stop.is_set()

    def halt():
        stop.set()
        return collector.cpu.collect.return_value

    collector.cpu.collect.side_effect = halt
    callback = Mock()
    collector.run(callback, Ready())
    callback.assert_not_called()


def test_collect_calls_are_serialized(collector):
    entered, release = threading.Event(), threading.Event()
    calls = []
    original = collector.cpu.collect.return_value

    def slow_cpu():
        calls.append(threading.get_ident())
        entered.set()
        assert release.wait(3)
        return original

    collector.cpu.collect.side_effect = slow_cpu
    workers = [threading.Thread(target=collector.collect) for _ in range(2)]
    try:
        workers[0].start()
        assert entered.wait(3)
        workers[1].start()
        assert len(calls) == 1
    finally:
        release.set()
        for worker in workers:
            if worker.ident is not None:
                worker.join(timeout=5)
    assert len(calls) == 2 and all(not worker.is_alive() for worker in workers)
