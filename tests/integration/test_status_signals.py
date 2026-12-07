import signal
import socket
import subprocess
import sys
import threading
import time

import pytest

from network_monitor.common.models import SystemMetricsSnapshot
from network_monitor.common.protocol import message, recv_message, send_message


@pytest.mark.parametrize("sig", [signal.SIGINT, signal.SIGTERM])
def test_status_process_active_agents_and_signals(tmp_path, sig):
    with socket.socket() as reserve:
        reserve.bind(("127.0.0.1", 0))
        port = reserve.getsockname()[1]
    config, hosts = tmp_path / "admin.toml", tmp_path / "hosts.toml"
    config.write_text(
        f'[server]\nhost="127.0.0.1"\nport={port}\n[monitor]\nheartbeat_timeout=10.0\n[logging]\nlevel="DEBUG"\nfile="{tmp_path / "admin.log"}"'
    )
    hosts.write_text('[[hosts]]\nid="one"\nname="One"\n[[hosts]]\nid="two"\nname="Two"')
    stdout, stderr = tmp_path / "stdout", tmp_path / "stderr"
    peers = []
    with stdout.open("w") as out, stderr.open("w") as err:
        child = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "network_monitor.admin",
                "--config",
                str(config),
                "--hosts",
                str(hosts),
                "--status",
                "--refresh-interval",
                "0.1",
            ],
            stdout=out,
            stderr=err,
        )

        def wait(text):
            deadline = time.monotonic() + 5
            while text not in stdout.read_text():
                assert child.poll() is None, stderr.read_text()
                assert time.monotonic() < deadline, stdout.read_text()
                threading.Event().wait(0.01)

        try:
            wait("Offline: 2")
            assert "NOT AVAILABLE" in stdout.read_text()
            for identity in ("one", "two"):
                sock = socket.create_connection(("127.0.0.1", port))
                peers.append(sock)
                send_message(
                    sock,
                    message(
                        "register",
                        identity,
                        {
                            "agent_name": identity,
                            "hostname": "test",
                            "schema_version": 1,
                        },
                    ),
                )
                assert recv_message(sock, time.monotonic() + 2)["payload"]["accepted"]
                snapshot = SystemMetricsSnapshot(
                    identity, identity, "2026-12-06T00:00:00Z"
                )
                snapshot.cpu.usage_percent = 12.5
                send_message(sock, message("metrics", identity, snapshot.to_dict()))
            wait("Online: 2")
            wait("12.5%")
            send_message(peers[0], message("disconnect", "one"))
            wait("STALE")
            # Re-register so shutdown has two active sessions again.
            peers[0].close()
            peers[0] = socket.create_connection(("127.0.0.1", port))
            send_message(
                peers[0],
                message(
                    "register",
                    "one",
                    {"agent_name": "One", "hostname": "test", "schema_version": 1},
                ),
            )
            assert recv_message(peers[0], time.monotonic() + 2)["payload"]["accepted"]
            child.send_signal(sig)
            assert child.wait(timeout=4) == 0, stderr.read_text()
            assert stderr.read_text() == ""  # file logging cannot interleave status
            for sock in peers:
                sock.settimeout(1)
                assert sock.recv(1) == b""
        finally:
            for sock in peers:
                sock.close()
            if child.poll() is None:
                child.kill()
            child.wait()
