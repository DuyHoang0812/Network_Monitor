from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from network_monitor.agent.collector.disk import DiskCollector


def counter(read=100, write=200):
    return NS(read_bytes=read, write_bytes=write, read_count=3, write_count=4)


@pytest.fixture
def disk(monkeypatch, diagnostics, clock):
    state = NS(counters={"disk-a": counter()}, members={"disk-a"})
    monkeypatch.setattr("psutil.disk_partitions", lambda all=False: [])

    def counters(**kwargs):
        assert kwargs == {"perdisk": True, "nowrap": False}
        return state.counters

    monkeypatch.setattr("psutil.disk_io_counters", counters)
    collector = DiskCollector(diagnostics)
    monkeypatch.setattr(collector, "_aggregate_members", lambda counters: state.members)
    return collector, state


@pytest.mark.parametrize("elapsed", [1.0, 2.5, 0.0, -1.0])
def test_disk_delta(disk, clock, elapsed):
    collector, state = disk
    first = collector.collect()
    assert first.io.read_speed_bps is None
    assert first.devices["disk-a"].write_count == 4
    state.counters = {"disk-a": counter(350, 700)}
    clock.now += elapsed
    result = collector.collect()
    assert result.io.read_bytes == 350 and result.io.write_bytes == 700
    assert result.io.read_speed_bps == (250 / elapsed if elapsed > 0 else None)
    assert result.io.write_speed_bps == (500 / elapsed if elapsed > 0 else None)


def test_reset_hotplug_disconnect_and_missing(disk, clock):
    collector, state = disk
    collector.collect()
    clock.now += 1
    state.counters = {"disk-a": counter(1, 2), "disk-b": counter()}
    state.members.add("disk-b")
    result = collector.collect()
    assert result.devices["disk-a"].read_speed_bps is None
    assert result.devices["disk-b"].read_speed_bps is None
    assert result.io.read_speed_bps is None
    clock.now += 1
    state.counters = {"disk-b": counter(200, 400)}
    state.members = {"disk-b"}
    assert collector.collect().io.read_speed_bps is None
    assert set(collector._previous) == {"disk-b"}
    state.counters = None
    assert collector.collect().devices is None
    assert collector._previous == {}
    state.counters = {}
    state.members = set()
    assert collector.collect().devices == {}


@pytest.mark.parametrize("error", [PermissionError, FileNotFoundError, OSError])
def test_partitions_errors(monkeypatch, diagnostics, error):
    parts = [
        NS(device="virtual", mountpoint="/proc", fstype="proc"),
        NS(device="disk", mountpoint="/data", fstype="ext4"),
        NS(device="disk", mountpoint="/data", fstype="ext4"),
    ]
    monkeypatch.setattr("psutil.disk_partitions", lambda all=False: parts)

    def usage(path):
        raise error("mount unavailable")

    monkeypatch.setattr("psutil.disk_usage", usage)
    result = DiskCollector(diagnostics)._partitions()
    assert len(result) == 1
    assert result[0].device == "disk" and result[0].total_bytes is None
    assert "disk.partition" in diagnostics.errors
    monkeypatch.setattr(
        "psutil.disk_usage", lambda path: NS(total=1000, used=250, free=750, percent=25)
    )
    result = DiskCollector(diagnostics)._partitions()[0]
    assert (
        result.total_bytes,
        result.used_bytes,
        result.free_bytes,
        result.usage_percent,
    ) == (1000, 250, 750, 25)


def test_topology_excludes_partition_stack_loop(monkeypatch, diagnostics, tmp_path):
    root = tmp_path / "block"
    for name in ("physical", "partition", "stack", "loop"):
        (root / name / "slaves").mkdir(parents=True)
    (root / "partition" / "partition").touch()
    (root / "stack" / "slaves" / "physical").touch()
    (root / "loop" / "loop").mkdir()
    monkeypatch.setattr(
        "network_monitor.agent.collector.disk.Path",
        lambda path: root if str(path) == "/sys/class/block" else Path(path),
    )
    collector = DiskCollector(diagnostics)
    assert collector._aggregate_members(
        dict.fromkeys(["physical", "partition", "stack", "loop"])
    ) == {"physical"}
    assert collector._aggregate_members({"missing": counter()}) is None
    assert "disk.topology" in diagnostics.errors
