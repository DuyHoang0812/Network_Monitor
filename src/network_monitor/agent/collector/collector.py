"""Sequential sampling with monotonic deadlines and a transport-neutral callback."""

import logging
import math
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime

from network_monitor.common.models import SystemMetricsSnapshot

from ._support import Diagnostics
from .cpu import CPUCollector
from .disk import DiskCollector
from .memory import MemoryCollector
from .network import NetworkCollector
from .process import ProcessCollector
from .system import SystemCollector

logger = logging.getLogger(__name__)


class SystemMetricsCollector:
    """Use one instance per sampling worker; run owns no background threads.

    Construction primes CPU, disk, network and process baselines without waiting.
    collect() samples immediately; run() waits one interval before its first output.
    """

    def __init__(self, agent_id: str, agent_name: str, interval: float = 1.0) -> None:
        if not isinstance(agent_id, str) or not agent_id.strip():
            raise ValueError("agent_id must be a non-empty string")
        if not isinstance(agent_name, str) or not agent_name.strip():
            raise ValueError("agent_name must be a non-empty string")
        if (
            isinstance(interval, bool)
            or not isinstance(interval, (int, float))
            or not math.isfinite(interval)
            or interval <= 0
        ):
            raise ValueError("interval must be finite and greater than zero")
        self.agent_id = agent_id.strip()
        self.agent_name = agent_name.strip()
        self.interval = float(interval)
        self._diagnostics = Diagnostics()
        self._lock = threading.Lock()
        self._run_lock = threading.Lock()
        self.system = SystemCollector(self._diagnostics)
        self.cpu = CPUCollector(self._diagnostics)
        self.memory = MemoryCollector(self._diagnostics)
        self.disk = DiskCollector(self._diagnostics)
        self.network = NetworkCollector(self._diagnostics)
        self.processes = ProcessCollector(self._diagnostics)
        for name in ("cpu", "disk", "network", "processes"):
            self._diagnostics.attempt(
                f"{name}.baseline", getattr(self, name).collect, None
            )
        logger.info(
            "Collector initialized for agent %s (interval %.3fs)",
            self.agent_id,
            interval,
        )

    def collect(self) -> SystemMetricsSnapshot:
        with self._lock:
            started = time.monotonic()
            self._diagnostics.begin()
            snapshot = SystemMetricsSnapshot(
                agent_id=self.agent_id,
                agent_name=self.agent_name,
                timestamp=datetime.now(UTC).isoformat(),
            )
            for name in ("system", "cpu", "memory", "disk", "network", "processes"):
                value = self._diagnostics.attempt(
                    name,
                    getattr(self, name).collect,
                    getattr(snapshot, name),
                )
                if not isinstance(value, type(getattr(snapshot, name))):
                    self._diagnostics.report(
                        name, "Collector returned an invalid or unavailable section"
                    )
                    value = getattr(snapshot, name)
                setattr(snapshot, name, value)
            snapshot.collection_errors = dict(self._diagnostics.errors)
            logger.debug("Snapshot collected in %.4fs", time.monotonic() - started)
            return snapshot

    def run(
        self,
        on_snapshot: Callable[[SystemMetricsSnapshot], None],
        stop_event: threading.Event | None = None,
    ) -> None:
        if not self._run_lock.acquire(blocking=False):
            raise RuntimeError("Collector is already running")
        stop = stop_event if stop_event is not None else threading.Event()
        deadline = time.monotonic() + self.interval
        try:
            while not stop.wait(max(0.0, deadline - time.monotonic())):
                snapshot = self.collect()
                if stop.is_set():
                    break
                # Callback errors propagate to the caller: transport/output owns recovery.
                on_snapshot(snapshot)
                deadline += self.interval
                now = time.monotonic()
                if deadline <= now:
                    skipped = math.floor((now - deadline) / self.interval) + 1
                    deadline += skipped * self.interval
                    logger.debug("Skipped %d expired collection deadlines", skipped)
        finally:
            self._run_lock.release()
            logger.info("Collector stopped for agent %s", self.agent_id)
