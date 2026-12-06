from contextlib import nullcontext
from types import SimpleNamespace as NS

import psutil
import pytest

from network_monitor.agent.collector.process import ProcessCollector, sort_processes
from network_monitor.common.models import ProcessInfo


class FakeProcess:
    def __init__(
        self, pid, created=10.0, cpu=1.0, status="sleeping", memory=1.0, error=None
    ):
        self.pid, self.created, self.cpu = pid, created, cpu
        self.status, self.memory, self.error = status, memory, error
        self.alive = True

    def is_running(self):
        if self.error:
            raise self.error
        return self.alive

    def create_time(self):
        return self.created

    def oneshot(self):
        return nullcontext()

    def as_dict(self, attrs, ad_value):
        assert "cmdline" not in attrs and "environ" not in attrs
        assert ad_value is None
        return {
            "pid": self.pid,
            "ppid": 1,
            "name": "test-process",
            "username": "test-user",
            "status": self.status,
            "memory_percent": self.memory,
            "memory_info": NS(rss=2048, vms=4096),
            "num_threads": 2,
            "create_time": self.created,
            "cpu_times": NS(user=self.cpu, system=0),
        }


def test_process_cpu_pid_reuse_cleanup(monkeypatch, diagnostics, clock):
    first = FakeProcess(101)
    second = FakeProcess(202, status="running", memory=2)
    items = [first, second]
    monkeypatch.setattr("psutil.process_iter", lambda: iter(items))
    collector = ProcessCollector(diagnostics)
    result = collector.collect()
    assert all(p.cpu_percent is None for p in result.items)
    clock.now += 1
    first.cpu += 2.5
    second.cpu += 0.5
    result = collector.collect("cpu")
    assert [p.pid for p in result.items] == [101, 202]
    assert result.items[0].cpu_percent == 250
    assert result.top_memory[0].pid == 202
    item = result.items[0]
    assert (
        item.ppid,
        item.name,
        item.username,
        item.memory_rss_bytes,
        item.memory_vms_bytes,
        item.num_threads,
    ) == (1, "test-process", "test-user", 2048, 4096, 2)
    assert result.running_processes == 1 and result.sleeping_processes == 1
    first.created += 10
    clock.now += 1
    result = collector.collect()
    assert result.items[0].cpu_percent is None
    assert (101, 10) not in collector._previous
    items.clear()
    result = collector.collect()
    assert result.total_processes == 0 and result.items == []
    assert collector._previous == {}


@pytest.mark.parametrize(
    "error",
    [
        psutil.NoSuchProcess(1),
        psutil.ZombieProcess(1),
        psutil.AccessDenied(1),
        PermissionError("no"),
        OSError("bad"),
        ValueError("bad"),
        RuntimeError("unexpected"),
    ],
)
def test_individual_errors_do_not_break_list(monkeypatch, diagnostics, error):
    monkeypatch.setattr(
        "psutil.process_iter",
        lambda: iter([FakeProcess(1, error=error), FakeProcess(2)]),
    )
    result = ProcessCollector(diagnostics).collect()
    assert any(item.pid == 2 for item in result.items)
    assert result.total_processes == sum(
        [
            result.running_processes,
            result.sleeping_processes,
            result.stopped_processes,
            result.zombie_processes,
            result.other_processes,
        ]
    )
    assert diagnostics.errors


def test_status_counts_partial_and_disappeared(monkeypatch, diagnostics):
    processes = [
        FakeProcess(index + 1, status=status)
        for index, status in enumerate(
            [
                "running",
                "sleeping",
                "disk-sleep",
                "stopped",
                "tracing-stop",
                "zombie",
                "idle",
            ]
        )
    ]
    gone = FakeProcess(99)
    gone.alive = False
    processes.append(gone)
    partial = FakeProcess(100)
    original = partial.as_dict

    def fields(**kwargs):
        data = original(**kwargs)
        data["memory_info"] = None
        data["cpu_times"] = None
        return data

    partial.as_dict = fields
    processes.append(partial)
    monkeypatch.setattr("psutil.process_iter", lambda: iter(processes))
    result = ProcessCollector(diagnostics).collect()
    assert result.total_processes == 8
    assert (
        result.running_processes,
        result.sleeping_processes,
        result.stopped_processes,
        result.zombie_processes,
        result.other_processes,
    ) == (1, 3, 2, 1, 1)
    assert next(p for p in result.items if p.pid == 100).memory_rss_bytes is None
    assert (
        "process.partial" in diagnostics.errors
        and "process.exited" in diagnostics.errors
    )


def test_sort_and_full_list(monkeypatch, diagnostics):
    items = [ProcessInfo(2), ProcessInfo(1, cpu_percent=0, memory_percent=3)]
    assert sort_processes(items)[0].pid == 1
    assert sort_processes(items, "ram")[0].pid == 1
    with pytest.raises(ValueError):
        sort_processes(items, "invalid")
    monkeypatch.setattr(
        "psutil.process_iter", lambda: iter([FakeProcess(i) for i in range(30)])
    )
    result = ProcessCollector(diagnostics).collect()
    assert len(result.items) == 30 and len(result.top_memory) == 10


def test_identity_changes_during_read(monkeypatch, diagnostics):
    process = FakeProcess(1)
    original = process.as_dict

    def changed(**kwargs):
        values = original(**kwargs)
        values["create_time"] += 1
        return values

    process.as_dict = changed
    monkeypatch.setattr("psutil.process_iter", lambda: iter([process]))
    result = ProcessCollector(diagnostics).collect()
    assert result.items == [] and "process.exited" in diagnostics.errors
