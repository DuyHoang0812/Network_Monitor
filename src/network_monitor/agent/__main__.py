"""Standalone collector CLI. JSON Lines go to stdout; logs go to stderr/file."""

import argparse
import logging
import signal
import sys
import threading
import time
from pathlib import Path
from types import FrameType

from network_monitor.agent.client import TCPClient
from network_monitor.agent.collector import SystemMetricsCollector
from network_monitor.common.config import (
    configure_logging,
    load_agent_config,
    load_connection_config,
)
from network_monitor.common.models import SystemMetricsSnapshot

logger = logging.getLogger("network_monitor.agent")


class _AgentStopEvent(threading.Event):
    """Observe SIGINT without raising asynchronously inside Condition.wait()."""

    def __init__(self) -> None:
        super().__init__()
        self.interrupted = False

    def is_set(self) -> bool:
        return self.interrupted or super().is_set()

    def wait(self, timeout: float | None = None) -> bool:
        # Signal handlers only assign a flag. Poll it without shortening the
        # caller's collection deadline or waiting an entire long interval.
        deadline = None if timeout is None else time.monotonic() + timeout
        while not self.is_set():
            remaining = None if deadline is None else deadline - time.monotonic()
            if remaining is not None and remaining <= 0:
                return self.is_set()
            if super().wait(0.1 if remaining is None else min(0.1, remaining)):
                return True
        return True


def _number(value: float | None, unit: str = "") -> str:
    return "N/A" if value is None else f"{value:.1f}{unit}"


def summary(snapshot: SystemMetricsSnapshot) -> str:
    totals = snapshot.network.totals
    count = snapshot.processes.total_processes
    return (
        f"{snapshot.timestamp} [{snapshot.agent_id}] "
        f"CPU {_number(snapshot.cpu.usage_percent, '%')} | "
        f"RAM {_number(snapshot.memory.ram.usage_percent, '%')} | "
        f"Disk R/W {_number(snapshot.disk.io.read_speed_bps)}/"
        f"{_number(snapshot.disk.io.write_speed_bps)} B/s | "
        f"Net up/down {_number(totals.upload_speed_bps)}/"
        f"{_number(totals.download_speed_bps)} B/s | "
        f"Processes {count if count is not None else 'N/A'} | "
        f"Errors {len(snapshot.collection_errors)}"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Collect local Linux system metrics")
    parser.add_argument("--config", type=Path, default=Path("config/agent.toml"))
    parser.add_argument(
        "--once", action="store_true", help="Output one sampled snapshot"
    )
    parser.add_argument("--json", action="store_true", help="Output JSON Lines")
    parser.add_argument(
        "--connect", action="store_true", help="Stream metrics to Admin"
    )
    args = parser.parse_args()
    if args.connect and (args.once or args.json):
        parser.error("--connect cannot be combined with --once or --json")
    try:
        config = load_agent_config(args.config)
        configure_logging(config)
        network = load_connection_config(args.config) if args.connect else None
    except (OSError, ValueError, TypeError) as exc:
        print(f"ERROR: Cannot load Agent configuration/logging: {exc}", file=sys.stderr)
        return 2
    stop = _AgentStopEvent()

    def request_stop(_signum: int, _frame: FrameType | None) -> None:
        # Only assign a flag: acquiring the Event lock from a signal handler
        # could deadlock if SIGINT arrives while wait() holds that same lock.
        stop.interrupted = True

    previous_sigint = signal.signal(signal.SIGINT, request_stop)
    previous_sigterm = signal.signal(signal.SIGTERM, request_stop)
    client = None
    logger.info("Agent starting: %s (%s)", config.agent_id, config.agent_name)
    try:
        collector = SystemMetricsCollector(
            config.agent_id, config.agent_name, config.interval
        )

        def output(snapshot: SystemMetricsSnapshot) -> None:
            print(snapshot.to_json() if args.json else summary(snapshot), flush=True)
            if args.once:
                stop.set()

        if network:
            client = TCPClient(network, config.agent_id, config.agent_name).start()
        collector.run(client.submit if client else output, stop)
    except KeyboardInterrupt:
        # run() has already unwound in this thread. Do not reacquire an Event
        # lock whose wait/set operation may have been interrupted by SIGINT.
        logger.info("Agent interrupted; stopping safely")
    except Exception:
        logger.exception("Agent stopped after a fatal collection/output error")
        return 1
    finally:
        if client:
            client.stop()
        signal.signal(signal.SIGTERM, previous_sigterm)
        signal.signal(signal.SIGINT, previous_sigint)
        logger.info("Agent stopped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
