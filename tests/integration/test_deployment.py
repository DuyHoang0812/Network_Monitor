"""Deployment regressions: service termination and configuration outside the repo."""

import signal
import socket
import subprocess
import sys
import time

import pytest
from test_tcp_runtime import wait_for


@pytest.mark.parametrize("sig", [signal.SIGINT, signal.SIGTERM])
@pytest.mark.parametrize("connect", [False, True])
def test_agent_signal_during_long_collection_wait(tmp_path, sig, connect):
    # Keep an unused port reserved: no external Admin can accidentally accept it.
    with socket.socket() as reserve:
        reserve.bind(("127.0.0.1", 0))
        config = tmp_path / "agent.toml"
        log = tmp_path / "agent.log"
        config.write_text(f'''[agent]
id="service-test"
name="Service Test"
[collector]
interval=60
[server]
host="127.0.0.1"
port={reserve.getsockname()[1]}
[connection]
reconnect_interval=60
[logging]
file="{log}"
''')
        command = [
            sys.executable,
            "-m",
            "network_monitor.agent",
            "--config",
            str(config),
        ]
        if connect:
            command.append("--connect")
        child = subprocess.Popen(
            command, cwd=tmp_path, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE
        )
        try:
            wait_for(
                lambda: log.exists() and "Collector initialized" in log.read_text()
            )
            if connect:
                wait_for(lambda: "retry in" in log.read_text())
            # Allow the main thread to enter Event.wait(60), where the old
            # flag-only handler failed to wake it within systemd's stop timeout.
            time.sleep(0.1)
            child.send_signal(sig)
            _, errors = child.communicate(timeout=4)
            assert child.returncode == 0, errors.decode()
            assert b"Traceback" not in errors
            assert "Collector stopped" in log.read_text()
            assert "Agent stopped" in log.read_text()
        finally:
            if child.poll() is None:
                child.kill()
            child.communicate(timeout=4)


@pytest.mark.parametrize(
    "content",
    [
        'logging="invalid"',
        "logging=[]",
        "[logging]\nfile=false",
        "[logging]\nfile=0",
        '[logging]\nfile=""',
    ],
)
def test_admin_invalid_logging_has_configuration_exit(tmp_path, content):
    config = tmp_path / "admin.toml"
    config.write_text(content)
    result = subprocess.run(
        [sys.executable, "-m", "network_monitor.admin", "--config", str(config)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=5,
        check=False,
    )
    assert result.returncode == 2
    assert "ERROR:" in result.stderr and "[logging]" in result.stderr
    assert "Traceback" not in result.stderr


@pytest.mark.parametrize("role", ["admin", "agent"])
def test_missing_configuration_outside_repository(tmp_path, role):
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            f"network_monitor.{role}",
            "--config",
            str(tmp_path / "missing.toml"),
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=5,
        check=False,
    )
    assert result.returncode == 2
    assert "ERROR:" in result.stderr and "missing.toml" in result.stderr
    assert "Traceback" not in result.stderr


def test_process_view_disconnect_retention_and_recovery():
    """Keep Process View open across a real TCP disconnect and a new session."""
    import asyncio

    from test_multi_agent_runtime import Rig

    from network_monitor.common.models import ProcessInfo, SystemMetricsSnapshot
    from network_monitor.common.protocol import message, send_message
    from network_monitor.tui.app import NetworkMonitorApp

    rig = Rig(timeout=30, stale=5)
    peers = []

    def publish(sock, pid):
        snapshot = SystemMetricsSnapshot("one", "One", "2026-12-07T00:00:00Z")
        snapshot.processes.items = [ProcessInfo(pid, name=f"process-{pid}")]
        send_message(sock, message("metrics", "one", snapshot.to_dict()))

    async def until(predicate):
        async with asyncio.timeout(3):
            while not predicate():
                await asyncio.sleep(0.01)

    async def run():
        first = rig.raw()
        other = rig.raw("two")
        peers.extend((first, other))
        publish(first, 101)
        rig.wait(lambda: rig.provider.get_latest_snapshot("one") is not None)
        app = NetworkMonitorApp(rig.provider, 0.05)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.press("enter", "p")
            screen = app.screen
            table = screen.processes.table
            assert table.get_row_at(0)[0] == 101
            retained = rig.provider.get_latest_snapshot("one")
            history = rig.provider.get_history("one")
            first.close()
            await until(
                lambda: "OFFLINE" in screen.query_one("#detail-identity").render().plain
            )
            assert "STALE" in screen.query_one("#detail-identity").render().plain
            age = rig.provider.get_agent("one").metrics_age
            assert rig.provider.get_latest_snapshot("one") is retained
            assert rig.provider.get_history("one") == history
            # Agent two still transmits while the retained process row is visible.
            rig.metrics(other, "two", 26)
            assert rig.provider.get_agent_status("two") == "ONLINE"
            assert table.get_row_at(0)[0] == 101
            await asyncio.sleep(0.05)
            assert rig.provider.get_agent("one").metrics_age > age
            new = rig.raw()
            peers.append(new)
            assert rig.provider.get_agent("one").stale
            publish(new, 202)
            await until(lambda: table.get_row_at(0)[0] == 202)
            assert not rig.provider.get_agent("one").stale
            assert (
                len({sample.session_id for sample in rig.provider.get_history("one")})
                == 2
            )
            await pilot.press("q", "q")

    try:
        asyncio.run(run())
    finally:
        for peer in peers:
            peer.close()
        rig.close()
