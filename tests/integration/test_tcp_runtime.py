import socket
import struct
import threading
import time
from dataclasses import replace

import pytest

from network_monitor.admin.server import TCPServer
from network_monitor.agent.client import ConnectionState, TCPClient
from network_monitor.agent.collector import SystemMetricsCollector
from network_monitor.common.config import ConnectionConfig
from network_monitor.common.protocol import message, recv_message, send_message


def wait_for(predicate, timeout=4):
    deadline = time.monotonic() + timeout
    while not predicate():
        assert time.monotonic() < deadline, "Condition timed out"
        threading.Event().wait(0.01)


@pytest.fixture
def config():
    return ConnectionConfig(
        host="127.0.0.1",
        heartbeat_interval=0.08,
        heartbeat_timeout=0.4,
        reconnect_interval=0.05,
        connect_timeout=0.2,
        registration_timeout=0.2,
        io_timeout=0.1,
    )


@pytest.fixture
def server(config):
    server = TCPServer(config, {"one", "two"}).start(port=0)
    yield server
    server.stop()
    assert not server.workers and not server.sessions


def raw(server, identity="one"):
    sock = socket.create_connection(server.address, timeout=1)
    send_message(
        sock,
        message(
            "register",
            identity,
            {"agent_name": identity, "hostname": "local", "schema_version": 1},
        ),
    )
    ack = recv_message(sock, time.monotonic() + 1)
    return sock, ack


def test_real_collectors_offline_restart_two_agents(config):
    reserve = socket.socket()
    reserve.bind(("127.0.0.1", 0))
    port = reserve.getsockname()[1]
    reserve.close()
    cfg = replace(config, port=port)
    clients = [
        TCPClient(cfg, identity, identity).start() for identity in ("one", "two")
    ]
    stop = threading.Event()
    collectors = [
        SystemMetricsCollector(identity, identity, 0.1) for identity in ("one", "two")
    ]
    threads = [
        threading.Thread(target=c.run, args=(client.submit, stop))
        for c, client in zip(collectors, clients)
    ]
    server = None
    for thread in threads:
        thread.start()
    try:
        wait_for(lambda: all(c.collected >= 3 and c.attempts >= 2 for c in clients))
        assert all(c.dropped >= 1 for c in clients)
        server = TCPServer(cfg, {"one", "two"}).start()
        wait_for(lambda: server.received >= 6 and all(c.acks >= 2 for c in clients))
        server.stop()
        attempts = [c.attempts for c in clients]
        wait_for(lambda: all(c.attempts > n for c, n in zip(clients, attempts)))
        server = TCPServer(cfg, {"one", "two"}).start()
        wait_for(lambda: server.received >= 4)
        clients[0].stop()
        before = server.received
        wait_for(lambda: server.received > before + 1)
        assert clients[1].state == ConnectionState.CONNECTED
    finally:
        stop.set()
        for thread in threads:
            thread.join(2)
            assert not thread.is_alive()
        for client in clients:
            client.stop()
            assert not client.thread.is_alive()
        if server:
            server.stop()


def test_duplicate_cleanup(server):
    first, ack = raw(server)
    assert ack["payload"]["accepted"]
    second, ack = raw(server)
    assert not ack["payload"]["accepted"]
    second.close()
    assert "one" in server.sessions
    first.close()
    wait_for(lambda: not server.sessions)
    third, ack = raw(server)
    assert ack["payload"]["accepted"]
    third.close()
    unknown, ack = raw(server, "unknown")
    assert not ack["payload"]["accepted"]
    unknown.close()


@pytest.mark.parametrize("kind", ["metrics", "heartbeat", "register_ack", "disconnect"])
def test_before_registration(server, kind):
    payload = (
        SystemMetricsCollector("one", "one").collect().to_dict()
        if kind == "metrics"
        else {"accepted": True}
        if kind == "register_ack"
        else {}
    )
    with socket.create_connection(server.address) as sock:
        send_message(sock, message(kind, "one", payload))
        assert recv_message(sock, time.monotonic() + 1)["type"] == "error"
    wait_for(lambda: server.protocol_errors == 1)


@pytest.mark.parametrize(
    "mode", ["mismatch", "repeat", "unexpected", "malformed", "partial", "silent"]
)
def test_bad_client_isolated(server, config, mode):
    client = TCPClient(replace(config, port=server.address[1]), "two", "two").start()
    sock, _ = raw(server)
    try:
        if mode == "mismatch":
            send_message(sock, message("heartbeat", "two"))
        elif mode == "repeat":
            send_message(
                sock,
                message(
                    "register",
                    "one",
                    {"agent_name": "one", "hostname": "h", "schema_version": 1},
                ),
            )
        elif mode == "unexpected":
            send_message(sock, message("heartbeat_ack", "one"))
        elif mode == "malformed":
            sock.sendall(struct.pack("!I", 1) + b"!")
        elif mode == "partial":
            sock.sendall(b"\0")
        wait_for(lambda: "one" not in server.sessions)
        wait_for(lambda: client.acks >= 3)
        assert client.state == ConnectionState.CONNECTED
    finally:
        sock.close()
        client.stop()


def test_registration_partial_and_shutdown(server):
    sock = socket.create_connection(server.address)
    sock.sendall(b"\0")
    wait_for(lambda: bool(server.workers))
    wait_for(lambda: not server.workers)
    assert sock.recv(1) == b""
    sock.close()


def test_buffer_bounded(config):
    client = TCPClient(config, "one", "one")
    for item in range(100):
        client.submit(item)
    assert client.latest == 99 and client.dropped == 99
    client.start()
    client.stop()
    assert client.state == ConnectionState.STOPPED


@pytest.mark.parametrize(
    "response", ["reject", "wrong", "silent", "partial", "no_heartbeat"]
)
def test_client_retries_invalid_admin(config, response):
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    listener.settimeout(2)
    client = TCPClient(
        replace(config, port=listener.getsockname()[1]), "one", "one"
    ).start()
    sock, _ = listener.accept()
    try:
        recv_message(sock, time.monotonic() + 1)
        if response in ("reject", "wrong", "no_heartbeat"):
            send_message(
                sock,
                message(
                    "register_ack",
                    "wrong" if response == "wrong" else "one",
                    {"accepted": response != "reject"},
                ),
            )
        elif response == "partial":
            sock.sendall(b"\0")
        wait_for(lambda: client.attempts >= 2)
    finally:
        client.stop()
        sock.close()
        listener.close()
    assert not client.thread.is_alive()


def test_bind_failure_and_connection_limit(config):
    server = TCPServer(replace(config, max_connections=1), {"one"}).start(port=0)
    try:
        with pytest.raises(OSError):
            TCPServer(replace(config, port=server.address[1]), {"one"}).start()
        sock, _ = raw(server)
        with socket.create_connection(server.address) as extra:
            extra.settimeout(1)
            assert extra.recv(1) == b""
        sock.close()
    finally:
        server.stop()


def test_callback_failure_closes_only_session(server):
    def fail(value):
        raise RuntimeError("callback failed")

    server.on_metrics = fail
    sock, _ = raw(server)
    with sock:
        snapshot = SystemMetricsCollector("one", "one").collect()
        send_message(sock, message("metrics", "one", snapshot.to_dict()))
        wait_for(lambda: not server.sessions)


def test_stop_during_partial_registration(config):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        client = TCPClient(
            replace(config, port=listener.getsockname()[1], registration_timeout=30),
            "one",
            "one",
        ).start()
        sock, _ = listener.accept()
        with sock:
            recv_message(sock, time.monotonic() + 1)
            sock.sendall(b"\0")
            started = time.monotonic()
            client.stop()
            assert time.monotonic() - started < 1
            assert not client.thread.is_alive()


@pytest.mark.parametrize("error", [BrokenPipeError, ConnectionResetError])
def test_send_failure_recovers(server, config, monkeypatch, error):
    client = TCPClient(replace(config, port=server.address[1]), "one", "one")
    original = client._send
    failed = threading.Event()

    def send(sock, kind, payload=None):
        if kind == "metrics" and not failed.is_set():
            failed.set()
            raise error("injected transport failure")
        return original(sock, kind, payload)

    monkeypatch.setattr(client, "_send", send)
    client.submit(SystemMetricsCollector("one", "one").collect())
    client.start()
    try:
        wait_for(failed.is_set)
        wait_for(
            lambda: client.attempts >= 2 and client.state == ConnectionState.CONNECTED
        )
        client.submit(SystemMetricsCollector("one", "one").collect())
        wait_for(lambda: server.received >= 1)
        assert client.dropped == 1
    finally:
        client.stop()


def test_connect_timeout_and_cancellation(config, monkeypatch):
    import errno
    from unittest.mock import Mock

    client = TCPClient(config, "one", "one")
    sock = Mock()
    sock.connect_ex.return_value = errno.EINPROGRESS
    monkeypatch.setattr(
        "network_monitor.agent.client.select.select", lambda *args: ([], [], [])
    )
    with pytest.raises(TimeoutError):
        client._connect(sock)
    client.stop_event.set()
    with pytest.raises(OSError, match="Stopping"):
        client._connect(sock)
