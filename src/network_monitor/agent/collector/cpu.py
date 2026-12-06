"""Nonblocking CPU time deltas with baselines owned by this instance."""

from typing import Any

import psutil

from network_monitor.common.models import CPUMetrics

from ._support import Diagnostics


def _usage(current: Any, previous: Any) -> float | None:
    deltas = {
        key: value - getattr(previous, key) for key, value in current._asdict().items()
    }
    if any(value < 0 for value in deltas.values()):
        return None
    # Linux guest times are already included in user/nice; iowait is idle time.
    total = sum(deltas.values()) - deltas.get("guest", 0) - deltas.get("guest_nice", 0)
    idle = deltas.get("idle", 0) + deltas.get("iowait", 0)
    return min(100.0, max(0.0, (total - idle) / total * 100)) if total > 0 else None


class CPUCollector:
    def __init__(self, diagnostics: Diagnostics) -> None:
        self.diagnostics = diagnostics
        self._previous: tuple[Any, list[Any]] | None = None

    def collect(self) -> CPUMetrics:
        total = psutil.cpu_times()
        cores = psutil.cpu_times(percpu=True)
        result = CPUMetrics()
        if self._previous is not None:
            old_total, old_cores = self._previous
            result.usage_percent = _usage(total, old_total)
            if len(cores) == len(old_cores):
                values = [_usage(now, old) for now, old in zip(cores, old_cores)]
                if all(value is not None for value in values):
                    result.per_core_percent = [
                        value for value in values if value is not None
                    ]
        self._previous = total, cores
        result.physical_cores = self.diagnostics.attempt(
            "cpu.physical_cores",
            lambda: psutil.cpu_count(logical=False),
            None,
        )
        result.logical_cores = psutil.cpu_count()
        if result.physical_cores is None:
            self.diagnostics.report(
                "cpu.physical_cores", "Physical core count unavailable"
            )
        freq = self.diagnostics.attempt("cpu.frequency", psutil.cpu_freq, None)
        if freq is None:
            self.diagnostics.report("cpu.frequency", "CPU frequency unavailable")
        else:
            result.frequency_current_mhz = freq.current if freq.current > 0 else None
            result.frequency_min_mhz = freq.min if freq.min > 0 else None
            result.frequency_max_mhz = freq.max if freq.max > 0 else None
        load = self.diagnostics.attempt("cpu.load_average", psutil.getloadavg, None)
        if load is not None:
            result.load_average_1m, result.load_average_5m, result.load_average_15m = (
                load
            )
        return result
