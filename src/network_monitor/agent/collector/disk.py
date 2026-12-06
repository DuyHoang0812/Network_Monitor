"""Filesystem usage and disk byte rates; totals exclude partitions and stacked disks."""

import time
from pathlib import Path
from typing import Any

import psutil

from network_monitor.common.models import (
    DiskIOMetrics,
    DiskMetrics,
    DiskPartitionMetrics,
)

from ._support import Diagnostics, rate

PSEUDO_FILESYSTEMS = {
    "proc",
    "sysfs",
    "devtmpfs",
    "devpts",
    "tmpfs",
    "cgroup",
    "cgroup2",
    "securityfs",
    "debugfs",
    "tracefs",
    "pstore",
    "configfs",
    "fusectl",
    "mqueue",
    "hugetlbfs",
    "rpc_pipefs",
    "autofs",
    "binfmt_misc",
    "nsfs",
}


class DiskCollector:
    def __init__(self, diagnostics: Diagnostics) -> None:
        self.diagnostics = diagnostics
        self._previous: dict[str, tuple[float, Any]] = {}
        self._members: set[str] | None = None

    def _partitions(self) -> list[DiskPartitionMetrics]:
        partitions = []
        seen: set[str] = set()
        for part in psutil.disk_partitions(all=False):
            if part.fstype in PSEUDO_FILESYSTEMS or part.mountpoint in seen:
                continue
            seen.add(part.mountpoint)
            item = DiskPartitionMetrics(part.device, part.mountpoint, part.fstype)
            usage = self.diagnostics.attempt(
                "disk.partition",
                lambda mount=part.mountpoint: psutil.disk_usage(mount),
                None,
            )
            if usage is not None:
                item.total_bytes, item.used_bytes = usage.total, usage.used
                item.free_bytes, item.usage_percent = usage.free, usage.percent
            partitions.append(item)
        return partitions

    def _aggregate_members(self, counters: dict[str, Any]) -> set[str] | None:
        members = set()
        try:
            for name in counters:
                node = Path("/sys/class/block") / name
                if not node.exists():
                    raise OSError(f"Missing sysfs topology for {name}")
                if (node / "partition").exists():
                    continue
                if (node / "loop").exists():
                    continue
                # Count the underlying device, not both LVM/RAID and its backing disks.
                if any((node / "slaves").iterdir()):
                    continue
                members.add(name)
        except OSError as exc:
            self.diagnostics.report("disk.topology", str(exc))
            return None
        return members

    def collect(self) -> DiskMetrics:
        result = DiskMetrics()
        result.partitions = self.diagnostics.attempt(
            "disk.partitions", self._partitions, None
        )
        counters = self.diagnostics.attempt(
            "disk.io",
            lambda: psutil.disk_io_counters(perdisk=True, nowrap=False),
            None,
        )
        now = time.monotonic()
        if counters is None:
            self._previous = {}
            self._members = None
            return result
        result.devices = {}
        for name, current in counters.items():
            old = self._previous.get(name)
            elapsed = now - old[0] if old else 0.0
            result.devices[name] = DiskIOMetrics(
                current.read_bytes,
                current.write_bytes,
                current.read_count,
                current.write_count,
                rate(current.read_bytes, old[1].read_bytes if old else None, elapsed),
                rate(current.write_bytes, old[1].write_bytes if old else None, elapsed),
            )
        members = self._aggregate_members(counters)
        if members:
            selected = [result.devices[name] for name in members]
            result.io = DiskIOMetrics(
                sum(item.read_bytes for item in selected),
                sum(item.write_bytes for item in selected),
                sum(item.read_count for item in selected),
                sum(item.write_count for item in selected),
            )
            if members == self._members:
                for attr in ("read_speed_bps", "write_speed_bps"):
                    values = [getattr(item, attr) for item in selected]
                    if all(value is not None for value in values):
                        setattr(result.io, attr, sum(values))
        elif not counters:
            self.diagnostics.report("disk.io", "No disk counters available")
        self._members = members
        self._previous = {name: (now, value) for name, value in counters.items()}
        return result
