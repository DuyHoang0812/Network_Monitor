"""psutil RAM and swap semantics, without display unit conversion."""

import psutil

from network_monitor.common.models import MemoryMetrics, RAMMetrics, SwapMetrics

from ._support import Diagnostics


class MemoryCollector:
    def __init__(self, diagnostics: Diagnostics) -> None:
        self.diagnostics = diagnostics

    def collect(self) -> MemoryMetrics:
        result = MemoryMetrics()
        ram = self.diagnostics.attempt("memory.ram", psutil.virtual_memory, None)
        if ram is not None:
            result.ram = RAMMetrics(
                ram.total,
                ram.used,
                ram.available,
                ram.free,
                getattr(ram, "cached", None),
                getattr(ram, "buffers", None),
                ram.percent,
            )
        swap = self.diagnostics.attempt("memory.swap", psutil.swap_memory, None)
        if swap is not None:
            result.swap = SwapMetrics(swap.total, swap.used, swap.free, swap.percent)
        return result
