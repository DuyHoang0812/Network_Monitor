"""Installed-Wheel correctness smoke: two real Agents, Textual and cleanup.

Run using the isolated environment's Python with -I, from outside the repository.
This is a bounded operational check; it collects no performance measurements.
"""

import argparse
import asyncio
import json
import math
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import replace
from importlib import metadata, resources
from pathlib import Path

import psutil

import network_monitor
from network_monitor.admin.manager import MultiAgentManager
from network_monitor.admin.provider import DataProvider
from network_monitor.admin.server import TCPServer
from network_monitor.agent.client import TCPClient
from network_monitor.agent.collector import SystemMetricsCollector
from network_monitor.common.config import ConnectionConfig, HostConfig, MonitorConfig
from network_monitor.common.protocol import close_socket
from network_monitor.tui.app import NetworkMonitorApp


def wait_for(predicate, timeout=8):
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() >= deadline:
            raise AssertionError("Timed out waiting for application state")
        time.sleep(0.02)


def cli_smoke(directory):
    def run(*args):
        result = subprocess.run(
            args,
            cwd=directory,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        assert result.returncode == 0, result.stderr
        assert "Traceback" not in result.stderr
        return result.stdout

    for role in ("admin", "agent"):
        assert "--config" in run(
            sys.executable, "-I", "-m", f"network_monitor.{role}", "--help"
        )
    assert "--connect" in run(
        str(Path(sys.executable).parent / "networkmonitor"), "--help"
    )
    with socket.socket() as reserve:
        reserve.bind(("127.0.0.1", 0))
        port = reserve.getsockname()[1]
    admin = directory / "admin.toml"
    hosts = directory / "hosts.toml"
    agent = directory / "agent.toml"
    admin_log = directory / "admin.log"
    admin.write_text(f'''[server]
host="127.0.0.1"
port={port}
[monitor]
[logging]
file="{admin_log}"
''')
    hosts.write_text('[[hosts]]\nid="server-01"\n')
    agent.write_text(f'''[agent]
id="server-01"
name="Wheel Agent"
[collector]
interval=0.1
[server]
host="127.0.0.1"
port={port}
[connection]
[logging]
file="{directory / "agent.log"}"
''')
    snapshot = json.loads(
        run(
            sys.executable,
            "-I",
            "-m",
            "network_monitor.agent",
            "--config",
            str(agent),
            "--once",
            "--json",
        )
    )
    assert snapshot["schema_version"] == 1 and snapshot["agent_id"] == "server-01"
    assert snapshot["processes"]["items"]
    children = []
    with (directory / "stderr").open("w+") as errors:
        try:
            children.append(
                subprocess.Popen(
                    [
                        sys.executable,
                        "-I",
                        "-m",
                        "network_monitor.admin",
                        "--config",
                        str(admin),
                        "--hosts",
                        str(hosts),
                    ],
                    cwd=directory,
                    stdout=subprocess.DEVNULL,
                    stderr=errors,
                )
            )
            wait_for(
                lambda: (
                    admin_log.exists() and "Server listening" in admin_log.read_text()
                )
            )
            children.append(
                subprocess.Popen(
                    [
                        sys.executable,
                        "-I",
                        "-m",
                        "network_monitor.agent",
                        "--config",
                        str(agent),
                        "--connect",
                    ],
                    cwd=directory,
                    stdout=subprocess.DEVNULL,
                    stderr=errors,
                )
            )
            wait_for(lambda: "Agent registered: server-01" in admin_log.read_text())
            children[-1].send_signal(signal.SIGTERM)
            assert children[-1].wait(timeout=5) == 0
            wait_for(lambda: "Agent disconnected: server-01" in admin_log.read_text())
            children[0].send_signal(signal.SIGTERM)
            assert children[0].wait(timeout=5) == 0
            errors.seek(0)
            assert "Traceback" not in errors.read()
            with socket.socket() as probe:
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                probe.bind(("127.0.0.1", port))
        finally:
            for child in children:
                if child.poll() is None:
                    child.kill()
                child.wait(timeout=5)


async def operational_smoke(seconds):
    identities = ("server-01", "server-02")
    process = psutil.Process()
    baseline_threads = {t.ident for t in threading.enumerate()}
    baseline_fds = process.num_fds()
    manager = MultiAgentManager(
        tuple(HostConfig(i, i) for i in identities), MonitorConfig(8, 5)
    )
    provider = DataProvider(manager)
    cfg = ConnectionConfig(
        heartbeat_interval=0.5, heartbeat_timeout=5, reconnect_interval=1
    )
    server = TCPServer(cfg, manager.allowed_ids, on_event=manager.on_event).start(
        port=0
    )
    cfg = replace(cfg, port=server.address[1])
    clients, workers, stops, timers = [], [], [], []
    cycles = interruptions = 0
    started = time.monotonic()

    async def until(predicate):
        async with asyncio.timeout(8):
            while not predicate():
                await asyncio.sleep(0.02)

    try:
        assert provider.get_summary().offline_agents == 2
        for identity in identities:
            collector = SystemMetricsCollector(identity, identity, 1)
            client = TCPClient(cfg, identity, identity).start()
            stop = threading.Event()
            worker = threading.Thread(
                target=collector.run,
                args=(client.submit, stop),
                name=f"collect-{identity}",
            )
            clients.append(client)
            stops.append(stop)
            workers.append(worker)
            worker.start()
        app = NetworkMonitorApp(provider, 0.2)
        async with app.run_test(size=(120, 40)) as pilot:
            overview = app.screen
            timers.append(overview.refresh_timer)
            await until(
                lambda: all(
                    a.metrics_available and not a.stale for a in provider.list_agents()
                )
            )
            next_navigation = time.monotonic()
            next_interruption = started + seconds / 4
            previous_counts = [
                a.agent.snapshots_received for a in provider.list_agents()
            ]
            next_progress = time.monotonic() + 5
            while time.monotonic() - started < seconds:
                now = time.monotonic()
                if now >= next_navigation:
                    await pilot.press("enter", "p", "c", "m", "p", "left", "right")
                    detail = app.screen
                    assert detail.agent_id == overview.selected_agent_id
                    timers.append(detail.refresh_timer)
                    await pilot.resize_terminal(
                        80 if cycles % 2 else 120, 24 if cycles % 2 else 40
                    )
                    await pilot.press("q", "down" if cycles % 2 == 0 else "up")
                    cycles += 1
                    next_navigation = time.monotonic() + 8
                if interruptions < 3 and now >= next_interruption:
                    old = provider.get_latest_snapshot(identities[0])
                    history = provider.get_history(identities[0])
                    other_count = provider.get_agent(
                        identities[1]
                    ).agent.snapshots_received
                    with server.lock:
                        sock = server.sessions[identities[0]]
                    close_socket(sock)
                    await until(
                        lambda: provider.get_agent_status(identities[0]) == "OFFLINE"
                    )
                    row = provider.get_agent(identities[0])
                    assert (
                        row.stale and provider.get_latest_snapshot(identities[0]) is old
                    )
                    assert provider.get_history(identities[0]) == history
                    assert provider.get_agent_status(identities[1]) == "ONLINE"
                    await until(
                        lambda old=old: (
                            provider.get_latest_snapshot(identities[0]).session_id
                            != old.session_id
                        )
                    )
                    assert not provider.get_agent(identities[0]).stale
                    await until(
                        lambda other_count=other_count: (
                            provider.get_agent(identities[1]).agent.snapshots_received
                            > other_count
                        )
                    )
                    interruptions += 1
                    next_interruption = started + (interruptions + 1) * seconds / 4
                for identity in identities:
                    detail = provider.get_agent_detail(identity)
                    assert len(detail.history) <= 8
                    assert detail.latest.agent_id == identity
                    assert not detail.overview.stale
                if now >= next_progress:
                    counts = [
                        a.agent.snapshots_received for a in provider.list_agents()
                    ]
                    assert all(new > old for new, old in zip(counts, previous_counts))
                    previous_counts = counts
                    next_progress = now + 5
                await asyncio.sleep(0.1)
            assert interruptions == 3 and cycles >= 2
            assert all(len(provider.get_history(i)) == 8 for i in identities)
            assert all(a.agent.snapshots_received > 8 for a in provider.list_agents())
            await pilot.press("q")
        assert all(timer._task is None or timer._task.done() for timer in timers)
    finally:
        for stop in stops:
            stop.set()
        for worker in workers:
            worker.join(5)
        for client in clients:
            client.stop()
        server.stop()
    assert all(not worker.is_alive() for worker in workers)
    assert all(
        not client.thread.is_alive() and client.socket is None for client in clients
    )
    assert not server.workers and not server.sessions and not server.thread.is_alive()
    assert server.listener.fileno() == -1
    assert server.protocol_errors == server.callback_errors == 0
    assert {t.ident for t in threading.enumerate()} == baseline_threads
    assert process.num_fds() == baseline_fds
    print(
        f"Operational smoke passed: {time.monotonic() - started:.2f}s elapsed, two Agents, {interruptions} automatic reconnects, {cycles} navigation cycles, history limit 8, timers/threads/sockets/FDs cleaned up.",
        flush=True,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--installed-prefix", type=Path, required=True)
    parser.add_argument("--seconds", type=float, default=300)
    args = parser.parse_args()
    if not math.isfinite(args.seconds) or args.seconds < 20:
        parser.error("--seconds must be finite and at least 20")
    prefix = args.installed_prefix.absolute()
    imported = Path(network_monitor.__file__).resolve()
    assert imported.is_relative_to(prefix), (
        f"Source import instead of installed Wheel: {imported}"
    )
    direct_url = metadata.distribution("networkmonitor").read_text("direct_url.json")
    assert direct_url and not json.loads(direct_url).get("dir_info", {}).get(
        "editable", False
    )
    assert resources.files("network_monitor.tui").joinpath("styles.tcss").is_file()
    print(
        f"Installed import: {imported}; Python {sys.version.split()[0]}; psutil {metadata.version('psutil')}; Textual {metadata.version('textual')}",
        flush=True,
    )
    with tempfile.TemporaryDirectory(prefix="network-monitor-smoke-") as directory:
        cli_smoke(Path(directory))
    print(
        "Installed CLI/configuration/collection/TCP/SIGTERM smoke passed.", flush=True
    )
    asyncio.run(operational_smoke(args.seconds))


if __name__ == "__main__":
    main()
