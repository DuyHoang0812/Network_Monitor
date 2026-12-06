import json
import os
import select
import signal
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import psutil
import pytest

from network_monitor.agent.collector import SystemMetricsCollector

ROOT = Path(__file__).resolve().parents[2]


def config(tmp_path, interval=0.1):
    path = tmp_path / "agent.toml"
    path.write_text(
        f'[agent]\nid="integration-agent"\nname="Máy thử"\n[collector]\ninterval={interval}\n[logging]\nlevel="DEBUG"\nfile="{tmp_path / "logs" / "agent.log"}"\n'
    )
    return path


@pytest.mark.parametrize("json_mode", [False, True])
def test_once_real_cli(tmp_path, json_mode):
    command = [
        sys.executable,
        "-m",
        "network_monitor.agent",
        "--config",
        str(config(tmp_path)),
        "--once",
    ]
    if json_mode:
        command.append("--json")
    start = time.monotonic()
    result = subprocess.run(
        command, check=False, capture_output=True, text=True, timeout=20, cwd=ROOT
    )
    assert result.returncode == 0, result.stderr
    assert time.monotonic() - start >= 0.1
    assert len(result.stdout.splitlines()) == 1
    if json_mode:
        snapshot = json.loads(result.stdout)
        assert snapshot["agent_id"] == "integration-agent"
        assert snapshot["agent_name"] == "Máy thử"
        assert (
            datetime.fromisoformat(snapshot["timestamp"]).utcoffset().total_seconds()
            == 0
        )
    else:
        assert "CPU" in result.stdout and "Processes" in result.stdout
    log = (tmp_path / "logs" / "agent.log").read_text()
    assert "Agent starting" in log and "Collector stopped" in log
    assert '"schema_version"' not in log
    assert "Agent starting" in result.stderr


@pytest.mark.parametrize("json_mode", [False, True])
def test_continuous_sigint_cleanup(tmp_path, json_mode):
    # Keep the real module invocation; enable stack diagnostics only on timeout.
    (tmp_path / "sitecustomize.py").write_text(
        "import faulthandler, signal\nfaulthandler.register(signal.SIGUSR1)\n"
    )
    env = dict(os.environ)
    env["PYTHONPATH"] = str(tmp_path) + os.pathsep + env.get("PYTHONPATH", "")
    command = [
        sys.executable,
        "-m",
        "network_monitor.agent",
        "--config",
        str(config(tmp_path)),
    ]
    if json_mode:
        command.append("--json")
    with subprocess.Popen(
        command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=ROOT, env=env
    ) as process:
        try:
            lines = []
            buffer = b""
            deadline = time.monotonic() + 20
            while len(lines) < 3 and time.monotonic() < deadline:
                readable, _, _ = select.select([process.stdout], [], [], 1)
                if readable:
                    chunk = os.read(process.stdout.fileno(), 65536)
                    assert chunk, "Agent exited before producing snapshots"
                    buffer += chunk
                    while b"\n" in buffer:
                        line, buffer = buffer.split(b"\n", 1)
                        lines.append(line)
            assert len(lines) >= 3
            process.send_signal(signal.SIGINT)
            try:
                tail, errors = process.communicate(timeout=10)
            except subprocess.TimeoutExpired:
                process.send_signal(signal.SIGUSR1)
                time.sleep(0.1)
                process.kill()
                _, errors = process.communicate(timeout=5)
                pytest.fail(
                    f"SIGINT shutdown timed out; child diagnostics: {errors.decode()}"
                )
            assert process.returncode == 0, errors.decode()
            if json_mode:
                for line in lines + (buffer + tail).splitlines():
                    assert json.loads(line)["schema_version"] == 1
            assert b"Agent stopped" in errors
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate(timeout=5)
    assert not psutil.pid_exists(process.pid)


def test_help_and_console_entry_point():
    for command in (
        [sys.executable, "-m", "network_monitor.agent", "--help"],
        [str(Path(sys.executable).parent / "networkmonitor"), "--help"],
    ):
        result = subprocess.run(
            command, check=False, capture_output=True, text=True, timeout=10, cwd=ROOT
        )
        assert result.returncode == 0
        assert "--once" in result.stdout and "--json" in result.stdout


def test_real_snapshot_cross_thread_baseline():
    collector = SystemMetricsCollector("local-test", "Local Test", 0.1)
    result = []
    time.sleep(0.1)
    worker = threading.Thread(target=lambda: result.append(collector.collect()))
    worker.start()
    worker.join(timeout=15)
    assert not worker.is_alive()
    snapshot = result[0]
    assert 0 <= snapshot.cpu.usage_percent <= 100
    assert snapshot.cpu.per_core_percent and all(
        0 <= n <= 100 for n in snapshot.cpu.per_core_percent
    )
    assert snapshot.memory.ram.total_bytes == psutil.virtual_memory().total
    assert snapshot.system.hostname == os.uname().nodename
    assert snapshot.system.kernel_version == os.uname().release
    assert any(p.pid == os.getpid() for p in snapshot.processes.items)
    assert json.loads(snapshot.to_json())["schema_version"] == 1


def test_real_proc_reference_sources():
    collector = SystemMetricsCollector("reference", "Reference", 0.1)
    uptime_before = float(Path("/proc/uptime").read_text().split()[0])
    snapshot = collector.collect()
    uptime_after = float(Path("/proc/uptime").read_text().split()[0])
    assert uptime_before <= snapshot.system.uptime_seconds <= uptime_after
    meminfo = dict(
        line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines()
    )
    assert snapshot.memory.ram.total_bytes == int(meminfo["MemTotal"].split()[0]) * 1024
    assert (
        snapshot.memory.swap.total_bytes == int(meminfo["SwapTotal"].split()[0]) * 1024
    )
    release = dict(
        line.split("=", 1)
        for line in Path("/etc/os-release").read_text().splitlines()
        if "=" in line
    )
    assert snapshot.system.os_name == release["NAME"].strip('"')
    assert snapshot.cpu.logical_cores == os.cpu_count()
    counters = {
        line.split(":")[0].strip(): line.split(":")[1].split()
        for line in Path("/proc/net/dev").read_text().splitlines()[2:]
    }
    for interface in snapshot.network.interfaces:
        if interface.name in counters and interface.bytes_received is not None:
            assert interface.bytes_received <= int(counters[interface.name][0])
            assert interface.bytes_sent <= int(counters[interface.name][8])
    if snapshot.disk.partitions:
        for part in snapshot.disk.partitions:
            if part.total_bytes is not None:
                filesystem = os.statvfs(part.mount_point)
                assert part.total_bytes == filesystem.f_blocks * filesystem.f_frsize
                assert 0 <= part.usage_percent <= 100
    assert (
        abs(
            snapshot.cpu.load_average_1m
            - float(Path("/proc/loadavg").read_text().split()[0])
        )
        < 20
    )
