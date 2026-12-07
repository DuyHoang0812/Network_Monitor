"""Run the real Admin in a Linux pseudo-terminal, including terminal restoration."""

import os
import pty
import select
import signal
import socket
import subprocess
import sys
import termios
import time
from pathlib import Path

import pytest


@pytest.mark.parametrize("key", [b"q", b"\x03", None])
def test_real_tui_exit(tmp_path, key):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    config = tmp_path / "admin.toml"
    config.write_text(
        f'[server]\nhost="127.0.0.1"\nport={port}\n[monitor]\n[logging]\nfile="{tmp_path / "admin.log"}"\n'
    )
    master, slave = pty.openpty()
    before = termios.tcgetattr(slave)
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "network_monitor.admin",
            "--config",
            str(config),
            "--hosts",
            str(Path("config/hosts.toml").resolve()),
            "--tui",
        ],
        stdin=slave,
        stdout=slave,
        stderr=slave,
        env={**os.environ, "TERM": "xterm-256color"},
    )
    output = bytearray()
    try:
        deadline = time.monotonic() + 8
        while b"Server Overview" not in output and time.monotonic() < deadline:
            if select.select([master], [], [], 0.1)[0]:
                output.extend(os.read(master, 65536))
            assert process.poll() is None, bytes(output)
        assert b"Server Overview" in output
        if key is None:
            process.send_signal(signal.SIGTERM)
        else:
            os.write(master, key)
        while process.poll() is None and time.monotonic() < deadline:
            if select.select([master], [], [], 0.1)[0]:
                output.extend(os.read(master, 65536))
        assert process.wait(timeout=2) == 0, bytes(output)
        assert termios.tcgetattr(slave) == before
        assert b"Traceback" not in output and b"Server listening on" not in output
        with socket.socket() as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            probe.bind(("127.0.0.1", port))
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
        os.close(master)
        os.close(slave)
