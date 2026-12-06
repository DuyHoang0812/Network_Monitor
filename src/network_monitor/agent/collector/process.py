"""Full process list; instance-owned CPU deltas keyed by PID and creation time."""

import time
from collections import Counter
from typing import Literal

import psutil

from network_monitor.common.models import ProcessInfo, ProcessMetrics

from ._support import Diagnostics

SortKey = Literal["cpu", "ram", "pid"]


def sort_processes(items: list[ProcessInfo], by: SortKey = "pid") -> list[ProcessInfo]:
    if by == "pid":
        return sorted(items, key=lambda item: item.pid)
    if by not in ("cpu", "ram"):
        raise ValueError("Process sort must be cpu, ram or pid")
    attr = "cpu_percent" if by == "cpu" else "memory_percent"
    return sorted(
        items,
        key=lambda p: (
            getattr(p, attr) is None,
            -(getattr(p, attr) or 0.0),
            p.pid,
        ),
    )


class ProcessCollector:
    def __init__(self, diagnostics: Diagnostics) -> None:
        self.diagnostics = diagnostics
        self._previous: dict[tuple[int, float], tuple[float, float]] = {}

    def collect(self, sort_by: SortKey = "pid") -> ProcessMetrics:
        items = []
        baseline = {}
        denied = 0
        vanished = 0
        attrs = [
            "pid",
            "ppid",
            "name",
            "username",
            "status",
            "memory_percent",
            "memory_info",
            "num_threads",
            "create_time",
            "cpu_times",
        ]
        for process in psutil.process_iter():
            try:
                # Fresh identity check avoids trusting a cached Process after PID reuse.
                if not process.is_running():
                    vanished += 1
                    continue
                created = process.create_time()
                with process.oneshot():
                    info = process.as_dict(attrs=attrs, ad_value=None)
                if info["create_time"] != created or not process.is_running():
                    vanished += 1
                    continue
                now = time.monotonic()
                item = ProcessInfo(
                    pid=process.pid,
                    ppid=info["ppid"],
                    name=info["name"],
                    username=info["username"],
                    status=info["status"],
                    memory_percent=info["memory_percent"],
                    num_threads=info["num_threads"],
                    create_time=created,
                )
                if any(info[attr] is None for attr in attrs):
                    denied += 1
                memory = info["memory_info"]
                if memory is not None:
                    item.memory_rss_bytes, item.memory_vms_bytes = (
                        memory.rss,
                        memory.vms,
                    )
                cpu = info["cpu_times"]
                if cpu is not None:
                    total = cpu.user + cpu.system
                    key = process.pid, created
                    old = self._previous.get(key)
                    if old is not None and now > old[0] and total >= old[1]:
                        item.cpu_percent = (total - old[1]) / (now - old[0]) * 100
                    baseline[key] = now, total
                items.append(item)
            except (psutil.NoSuchProcess, psutil.ZombieProcess):
                vanished += 1
            except (psutil.AccessDenied, PermissionError) as exc:
                denied += 1
                items.append(ProcessInfo(pid=process.pid))
                self.diagnostics.report("process.access", type(exc).__name__)
            except (OSError, ValueError) as exc:
                self.diagnostics.report("process.read", f"{type(exc).__name__}: {exc}")
                items.append(ProcessInfo(pid=process.pid))
            except Exception as exc:  # noqa: BLE001 -- isolate errors to one process
                # Preserve the rest of the list even if one provider call fails unexpectedly.
                self.diagnostics.report("process.read", f"{type(exc).__name__}: {exc}")
                items.append(ProcessInfo(pid=process.pid))
        self._previous = baseline
        if denied:
            self.diagnostics.report(
                "process.partial", f"{denied} processes have unavailable fields"
            )
        if vanished:
            self.diagnostics.report(
                "process.exited", f"{vanished} processes disappeared during sampling"
            )
        counts = Counter(item.status for item in items)
        running = counts[psutil.STATUS_RUNNING]
        sleeping = counts[psutil.STATUS_SLEEPING] + counts[psutil.STATUS_DISK_SLEEP]
        stopped = counts[psutil.STATUS_STOPPED] + counts[psutil.STATUS_TRACING_STOP]
        zombies = counts[psutil.STATUS_ZOMBIE]
        return ProcessMetrics(
            total_processes=len(items),
            running_processes=running,
            sleeping_processes=sleeping,
            stopped_processes=stopped,
            zombie_processes=zombies,
            other_processes=len(items) - running - sleeping - stopped - zombies,
            items=sort_processes(items, sort_by),
            top_cpu=[
                p for p in sort_processes(items, "cpu") if p.cpu_percent is not None
            ][:10],
            top_memory=[
                p for p in sort_processes(items, "ram") if p.memory_percent is not None
            ][:10],
        )
