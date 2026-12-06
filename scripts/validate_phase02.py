"""Bounded local validation; no network connections or OS configuration changes.

Run: uv run python scripts/validate_phase02.py --seconds 300 --output /tmp/nm-runtime.json
"""

import argparse
import itertools
import json
import os
import re
import select
import signal
import statistics
import subprocess
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

import psutil

from network_monitor.agent.collector import SystemMetricsCollector

ROOT = Path(__file__).resolve().parents[1]


def stats(values):
    ordered = sorted(values)
    return {
        "min": min(values),
        "max": max(values),
        "mean": statistics.mean(values),
        "p95": ordered[max(0, int(len(ordered) * 0.95 + 0.999999) - 1)],
    }


def workloads():
    """One short CPU worker and 16 MiB allocation; always reap the child."""
    collector = SystemMetricsCollector("workload", "Workload", 0.1)
    code = "import time; data=bytearray(16*1024*1024); print('ready',flush=True); end=time.monotonic()+2; x=0\nwhile time.monotonic()<end: x+=1"
    with subprocess.Popen(
        [sys.executable, "-c", code], stdout=subprocess.PIPE, text=True
    ) as child:
        try:
            assert select.select([child.stdout], [], [], 5)[0], "Worker startup timeout"
            assert child.stdout.readline().strip() == "ready"
            snapshots = []
            for _ in range(6):
                time.sleep(0.2)
                snapshots.append(collector.collect())
            entries = [
                p for s in snapshots for p in s.processes.items if p.pid == child.pid
            ]
            assert entries, "Workload process not observed"
            assert max(p.memory_rss_bytes or 0 for p in entries) >= 16 * 1024 * 1024
            assert any(
                p.cpu_percent is not None and p.cpu_percent > 10 for p in entries
            )
            report = {
                "process_peak_cpu_percent": max(p.cpu_percent or 0 for p in entries),
                "process_peak_rss_bytes": max(p.memory_rss_bytes or 0 for p in entries),
                "system_cpu_percent": [s.cpu.usage_percent for s in snapshots],
                "per_core_peak_percent": max(
                    v for s in snapshots for v in s.cpu.per_core_percent or []
                ),
                "ram_used_bytes": [s.memory.ram.used_bytes for s in snapshots],
            }
            child.wait(timeout=5)
            snapshot = collector.collect()
            assert all(p.pid != child.pid for p in snapshot.processes.items)
            assert all(key[0] != child.pid for key in collector.processes._previous)
            report["process_reaped_and_baseline_cleaned"] = True
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=5)
    # Limit writes to 8 MiB. Do not drop kernel caches or require direct I/O.
    before = psutil.disk_io_counters(perdisk=True, nowrap=False) or {}
    with tempfile.TemporaryDirectory(prefix=".nm-disk-", dir=ROOT) as directory:
        path = Path(directory) / "bounded.bin"
        block = b"x" * (1024 * 1024)
        with path.open("wb") as stream:
            for _ in range(8):
                stream.write(block)
            stream.flush()
            os.fsync(stream.fileno())
        with path.open("rb") as stream:
            read_bytes = sum(
                len(chunk) for chunk in iter(lambda: stream.read(len(block)), b"")
            )
        assert read_bytes == 8 * 1024 * 1024
        time.sleep(0.2)
        after = psutil.disk_io_counters(perdisk=True, nowrap=False) or {}
        report["disk_workload"] = {
            "file_bytes": read_bytes,
            "per_device_write_delta": {
                name: value.write_bytes - before[name].write_bytes
                for name, value in after.items()
                if name in before and value.write_bytes > before[name].write_bytes
            },
            "note": "Read may be cached; concurrent host writes cannot be attributed exclusively to this file.",
        }
    report["network_workload"] = (
        "Not performed: no external traffic or sockets; formulas validated with mocks."
    )
    return report


def validate(seconds):
    report = {
        "python": sys.version,
        "psutil": psutil.__version__,
        "platform": os.uname().release,
    }
    with tempfile.TemporaryDirectory(prefix="nm-runtime-") as directory:
        directory = Path(directory)
        log_path = directory / "agent.log"
        config = directory / "agent.toml"
        config.write_text(
            f'[agent]\nid="runtime-validation"\nname="Runtime Validation"\n[collector]\ninterval=1.0\n[logging]\nlevel="DEBUG"\nfile="{log_path}"\n'
        )
        command = [
            sys.executable,
            "-m",
            "network_monitor.agent",
            "--config",
            str(config),
            "--json",
        ]
        # A second collector exposes baseline sizes without instrumenting production CLI.
        observer = SystemMetricsCollector("observer", "Observer")
        cache_sizes, rss, threads, json_sizes, received_at = [], [], [], [], []
        errors = Counter()
        buffer = b""
        started = time.monotonic()
        with (
            (directory / "stderr.log").open("wb") as stderr,
            subprocess.Popen(
                command, cwd=ROOT, stdout=subprocess.PIPE, stderr=stderr
            ) as child,
        ):
            proc = psutil.Process(child.pid)
            try:
                cpu_before = proc.cpu_times()
                while time.monotonic() - started < seconds:
                    readable, _, _ = select.select(
                        [child.stdout],
                        [],
                        [],
                        min(1, max(0, seconds - (time.monotonic() - started))),
                    )
                    if not readable:
                        assert child.poll() is None, "Agent crashed"
                        continue
                    chunk = os.read(child.stdout.fileno(), 1024 * 1024)
                    assert chunk, "Agent output closed unexpectedly"
                    buffer += chunk
                    while b"\n" in buffer:
                        line, buffer = buffer.split(b"\n", 1)
                        data = json.loads(line)
                        assert data["schema_version"] == 1
                        received_at.append(time.monotonic())
                        json_sizes.append(len(line))
                        errors.update(data["collection_errors"].keys())
                        rss.append(proc.memory_info().rss)
                        threads.append(proc.num_threads())
                        observer.collect()
                        cache_sizes.append(len(observer.processes._previous))
                cpu_after = proc.cpu_times()
                elapsed = time.monotonic() - started
                child.send_signal(signal.SIGINT)
                tail, _ = child.communicate(timeout=10)
                assert child.returncode == 0
                for line in (buffer + tail).splitlines():
                    json.loads(line)
                log = log_path.read_text()
                durations = [
                    float(v)
                    for v in re.findall(r"Snapshot collected in ([0-9.]+)s", log)
                ]
                skipped = sum(int(v) for v in re.findall(r"Skipped (\d+) expired", log))
                report.update(
                    {
                        "duration_seconds": elapsed,
                        "snapshot_count": len(received_at),
                        "interval_seconds": stats(
                            [b - a for a, b in itertools.pairwise(received_at)]
                        ),
                        "collection_duration_seconds": stats(durations),
                        "cpu_percent_one_core": (
                            (cpu_after.user + cpu_after.system)
                            - (cpu_before.user + cpu_before.system)
                        )
                        / elapsed
                        * 100,
                        "rss_bytes": stats(rss),
                        "rss_first_bytes": rss[0],
                        "rss_last_bytes": rss[-1],
                        "thread_count": stats(threads),
                        "json_size_bytes": stats(json_sizes),
                        "collection_error_count": sum(errors.values()),
                        "error_categories": dict(errors),
                        "skipped_deadlines": skipped,
                        "observer_process_baseline_size": stats(cache_sizes),
                        "observer_baseline_first_last": [
                            cache_sizes[0],
                            cache_sizes[-1],
                        ],
                        "safe_sigint_exit": child.returncode == 0,
                        "log_warning_count": log.count(" WARNING "),
                        "reference": {
                            "hostname_matches": observer.collect().system.hostname
                            == os.uname().nodename,
                            "ram_total_matches": observer.collect().memory.ram.total_bytes
                            == psutil.virtual_memory().total,
                            "loadavg_proc": Path("/proc/loadavg").read_text().strip(),
                            "uptime_proc": Path("/proc/uptime").read_text().strip(),
                            "proc_sources_readable": {
                                path: bool(Path(path).read_text())
                                for path in [
                                    "/proc/stat",
                                    "/proc/meminfo",
                                    "/proc/diskstats",
                                    "/proc/net/dev",
                                    "/etc/os-release",
                                ]
                            },
                        },
                    }
                )
            finally:
                if child.poll() is None:
                    child.kill()
                    child.communicate(timeout=5)
        report["agent_process_cleaned"] = not psutil.pid_exists(child.pid)
    report["workloads"] = workloads()
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=float, default=300)
    parser.add_argument("--output", type=Path, default=Path("/tmp/nm-runtime.json"))
    args = parser.parse_args()
    if args.seconds < 60:
        parser.error("--seconds must be at least 60")
    report = validate(args.seconds)
    args.output.write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
