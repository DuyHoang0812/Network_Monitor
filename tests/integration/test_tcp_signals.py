import signal
import socket
import subprocess
import sys
import time

import pytest

from network_monitor.common.protocol import message, recv_message, send_message


def wait_for(predicate):
    deadline = time.monotonic() + 4
    while not predicate():
        assert time.monotonic() < deadline
        time.sleep(0.01)


@pytest.mark.parametrize("sig", [signal.SIGINT, signal.SIGTERM])
@pytest.mark.parametrize(
    "stage", ["offline", "registering", "partial", "connected", "admin"]
)
def test_network_process_signals(tmp_path, sig, stage):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        listener.listen()
        listener.settimeout(3)
        config = tmp_path / "config.toml"
        config.write_text(f"""[agent]
id="one"
name="One"
[collector]
interval=0.05
[server]
host="127.0.0.1"
port={port}
[connection]
heartbeat_interval=0.1
heartbeat_timeout=1.0
reconnect_interval=30.0
[monitor]
heartbeat_timeout=1.0
""")
        hosts = tmp_path / "hosts.toml"
        hosts.write_text('[[hosts]]\nid="one"')
        command = [
            sys.executable,
            "-m",
            "network_monitor.agent",
            "--config",
            str(config),
            "--connect",
        ]
        if stage == "admin":
            listener.close()
            command = [
                sys.executable,
                "-m",
                "network_monitor.admin",
                "--config",
                str(config),
                "--hosts",
                str(hosts),
            ]
        elif stage == "offline":
            listener.close()
        log_path = tmp_path / "stderr"
        with log_path.open("w") as log:
            child = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=log)
            peers = []
            try:
                if stage == "admin":
                    wait_for(lambda: "Server listening" in log_path.read_text())
                    for _ in range(2):
                        peer = socket.create_connection(("127.0.0.1", port))
                        peer.sendall(b"\0")
                        peers.append(peer)
                elif stage == "offline":
                    wait_for(lambda: "retry in" in log_path.read_text())
                else:
                    peer, _ = listener.accept()
                    peers.append(peer)
                    recv_message(peer, time.monotonic() + 2)
                    if stage == "partial":
                        peer.sendall(b"\0")
                    elif stage == "connected":
                        send_message(
                            peer, message("register_ack", "one", {"accepted": True})
                        )
                        wait_for(
                            lambda: "Registered with Admin" in log_path.read_text()
                        )
                child.send_signal(sig)
                assert child.wait(timeout=4) == 0, log_path.read_text()
            finally:
                for peer in peers:
                    peer.close()
                if child.poll() is None:
                    child.kill()
                child.wait()
