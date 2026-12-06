"""Standalone collector CLI. JSON Lines go to stdout; logs go to stderr/file."""

import argparse
import logging
import sys
import threading
from pathlib import Path

from network_monitor.agent.collector import SystemMetricsCollector
from network_monitor.common.config import configure_logging, load_agent_config
from network_monitor.common.models import SystemMetricsSnapshot

logger = logging.getLogger("network_monitor.agent")


def _number(value: float | int | None, unit: str = "") -> str:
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
    parser.add_argument("--once", action="store_true", help="Output one sampled snapshot")
    parser.add_argument("--json", action="store_true", help="Output JSON Lines")
    args = parser.parse_args()
    try:
        config = load_agent_config(args.config)
        configure_logging(config)
    except (OSError, ValueError) as exc:
        print(f"ERROR: Cannot load Agent configuration/logging: {exc}", file=sys.stderr)
        return 2
    stop = threading.Event()
    logger.info("Agent starting: %s (%s)", config.agent_id, config.agent_name)
    try:
        collector = SystemMetricsCollector(config.agent_id, config.agent_name, config.interval)

        def output(snapshot: SystemMetricsSnapshot) -> None:
            print(snapshot.to_json() if args.json else summary(snapshot), flush=True)
            if args.once:
                stop.set()

        collector.run(output, stop)
    except KeyboardInterrupt:
        stop.set()
        logger.info("Agent interrupted; stopping safely")
    except Exception:
        logger.exception("Agent stopped after a fatal collection/output error")
        return 1
    finally:
        logger.info("Agent stopped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
