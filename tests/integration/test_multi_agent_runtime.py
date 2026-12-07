"""Phase 04 application behavior over real TCP, with condition-based synchronization."""

import json
import socket
import struct
import threading
import time
from collections import deque
from dataclasses import replace

import psutil
import pytest

from network_monitor.admin.manager import MultiAgentManager
from network_monitor.admin.provider import DataProvider
from network_monitor.admin.server import TCPServer
from network_monitor.agent.client import TCPClient
from network_monitor.agent.collector import SystemMetricsCollector
from network_monitor.common.config import ConnectionConfig, HostConfig, MonitorConfig
from network_monitor.common.events import EventType
from network_monitor.common.models import SystemMetricsSnapshot
from network_monitor.common.protocol import message, recv_message, send_message


class Rig:
    def __init__(self, *, timeout=1.5, stale=0.15, legacy=None):
        self.manager = MultiAgentManager(
            (
                HostConfig("one", "Configured One"),
                HostConfig("two", "Configured Two"),
                HostConfig("disabled", "Disabled", False),
            ),
            MonitorConfig(4, stale),
        )
        self.provider = DataProvider(self.manager)
        self.changed = threading.Condition()
        self.events = deque(maxlen=200)
        self.config = ConnectionConfig(
            heartbeat_interval=0.05,
            heartbeat_timeout=timeout,
            reconnect_interval=0.05,
            io_timeout=0.2,
            registration_timeout=0.3,
            connect_timeout=0.3,
        )
        self.server = TCPServer(
            self.config, self.manager.allowed_ids, legacy, on_event=self.event
        ).start(port=0)

    def event(self, event):
        # A successful acquisition proves callbacks execute without the transport lock.
        assert self.server.lock.acquire(timeout=1)
        self.server.lock.release()
        self.manager.on_event(event)
        with self.changed:
            self.events.append(event)
            self.changed.notify_all()

    def wait(self, predicate, timeout=5):
        with self.changed:
            assert self.changed.wait_for(predicate, timeout), (
                "Application condition timed out"
            )

    def raw(self, identity="one", accepted=True):
        previous_session = (
            self.provider.get_agent(identity).agent.session_id if accepted else None
        )
        sock = socket.create_connection(self.server.address, timeout=2)
        send_message(
            sock,
            message(
                "register",
                identity,
                {
                    "agent_name": identity,
                    "hostname": "loopback",
                    "schema_version": 1,
                },
            ),
        )
        ack = recv_message(sock, time.monotonic() + 2)
        assert ack["payload"]["accepted"] == accepted
        if accepted:
            # The wire ACK precedes the REGISTERED callback. A retiring session
            # can still be ONLINE here, so wait for this connection's generation.
            self.wait(
                lambda: (
                    self.provider.get_agent_status(identity) == "ONLINE"
                    and self.provider.get_agent(identity).agent.session_id
                    != previous_session
                )
            )
        return sock

    def metrics(self, sock, identity="one", cpu=12.5):
        snapshot = SystemMetricsSnapshot(identity, identity, "2026-12-06T00:00:00Z")
        snapshot.cpu.usage_percent = cpu
        send_message(sock, message("metrics", identity, snapshot.to_dict()))
        self.wait(lambda: self.provider.get_agent(identity).cpu_percent == cpu)

    def close(self):
        self.server.stop()
        assert not self.server.thread.is_alive()
        assert not self.server.workers and not self.server.sessions
        assert self.provider.get_summary().online_agents == 0


@pytest.fixture
def rig():
    value = Rig()
    yield value
    value.close()


def test_initial_one_two_isolation_reconnect_and_event_order(rig):
    assert rig.provider.get_summary().offline_agents == 2
    assert all(not row.metrics_available for row in rig.provider.list_agents())
    with rig.raw() as one:
        assert rig.provider.get_agent_status("two") == "OFFLINE"
        assert not rig.provider.get_agent("one").metrics_available
        rig.metrics(one)
        old = rig.provider.get_latest_snapshot("one")
        with rig.raw("two") as two:
            rig.metrics(two, "two", 25)
            assert rig.provider.get_summary().online_agents == 2
            send_message(one, message("heartbeat", "one"))
            assert recv_message(one, time.monotonic() + 2)["type"] == "heartbeat_ack"
            send_message(one, message("disconnect", "one"))
            rig.wait(lambda: rig.provider.get_agent_status("one") == "OFFLINE")
            assert rig.provider.get_agent("one").stale
            assert rig.provider.get_latest_snapshot("one") is old
            assert (
                rig.provider.get_agent("one").agent.disconnect_reason
                == "graceful_disconnect"
            )
            rig.metrics(two, "two", 26)
            assert len(rig.provider.get_history("two")) == 2
            with rig.raw() as again:
                new = rig.provider.get_agent("one").agent.session_id
                assert new != old.session_id and rig.provider.get_agent("one").stale
                rig.metrics(again, cpu=13)
                assert not rig.provider.get_agent("one").stale
                assert [s.session_id for s in rig.provider.get_history("one")] == [
                    old.session_id,
                    new,
                ]
        events = [e for e in rig.events if e.session_id == old.session_id]
        assert [e.kind for e in events] == [
            EventType.REGISTERED,
            EventType.METRICS,
            EventType.HEARTBEAT,
            EventType.DISCONNECTED,
        ]
        assert [e.monotonic_at for e in events] == sorted(
            e.monotonic_at for e in events
        )
        assert len(rig.provider.list_agents()) == 2


@pytest.mark.parametrize("identity", ["one", "unknown", "disabled"])
def test_rejected_registration_has_no_business_events(rig, identity):
    with rig.raw() as one:
        rig.metrics(one)
        original = rig.provider.get_agent_detail("one")
        count = len(rig.events)
        with rig.raw(identity, accepted=False):
            pass
        send_message(one, message("heartbeat", "one"))
        recv_message(one, time.monotonic() + 2)
        rig.wait(lambda: len(rig.events) > count)
        assert all(e.kind == EventType.HEARTBEAT for e in list(rig.events)[count:])
        assert rig.provider.get_latest_snapshot("one") is original.latest
        assert (
            rig.provider.get_agent("one").agent.session_id
            == original.overview.agent.session_id
        )
        assert rig.provider.get_summary().total_agents == 2


def test_heartbeat_without_metrics_stales_but_stays_online(rig):
    with rig.raw() as sock:
        rig.metrics(sock)
        before = rig.provider.get_latest_snapshot("one")
        deadline = time.monotonic() + 3
        while not rig.provider.get_agent("one").stale:
            assert time.monotonic() < deadline
            send_message(sock, message("heartbeat", "one"))
            recv_message(sock, time.monotonic() + 1)
            threading.Event().wait(0.03)
        assert rig.provider.get_agent_status("one") == "ONLINE"
        assert rig.provider.get_latest_snapshot("one") is before
        assert len(rig.provider.get_history("one")) == 1


def test_metrics_do_not_extend_heartbeat_deadline():
    rig = Rig(timeout=0.3)
    try:
        with rig.raw() as sock, rig.raw("two") as other:
            rig.metrics(sock)
            # Keep only the other Agent alive while the first sends metrics without HB.
            deadline = time.monotonic() + 2
            while rig.provider.get_agent_status("one") == "ONLINE":
                assert time.monotonic() < deadline
                send_message(other, message("heartbeat", "two"))
                recv_message(other, time.monotonic() + 1)
                try:
                    send_message(
                        sock,
                        message(
                            "metrics",
                            "one",
                            SystemMetricsSnapshot(
                                "one", "One", "2026-12-06T00:00:00Z"
                            ).to_dict(),
                        ),
                    )
                except OSError:
                    break
                threading.Event().wait(0.03)
            rig.wait(lambda: rig.provider.get_agent_status("one") == "OFFLINE")
            assert (
                rig.provider.get_agent("one").agent.disconnect_reason
                == "heartbeat_timeout"
            )
            assert rig.provider.get_agent("one").stale
            assert rig.provider.get_agent_status("two") == "ONLINE"
    finally:
        rig.close()


@pytest.mark.parametrize("failure", ["invalid_snapshot", "malformed", "eof", "reset"])
def test_invalid_metrics_and_connection_failure_isolated(rig, failure):
    client = TCPClient(
        replace(rig.config, port=rig.server.address[1]), "two", "Two"
    ).start()
    sock = rig.raw()
    try:
        rig.metrics(sock)
        retained = rig.provider.get_latest_snapshot("one")
        history = rig.provider.get_history("one")
        if failure == "invalid_snapshot":
            value = message(
                "metrics",
                "one",
                SystemMetricsSnapshot("one", "One", "2026-12-06T00:00:00Z").to_dict(),
            )
            value["payload"]["processes"]["items"] = "invalid"
            data = json.dumps(value).encode()
            sock.sendall(struct.pack("!I", len(data)) + data)
        elif failure == "malformed":
            sock.sendall(struct.pack("!I", 1) + b"!")
        elif failure == "reset":
            sock.setsockopt(
                socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0)
            )
            sock.close()
        else:
            sock.close()
        rig.wait(lambda: rig.provider.get_agent_status("one") == "OFFLINE")
        reason = rig.provider.get_agent("one").agent.disconnect_reason
        assert (
            reason
            == {
                "invalid_snapshot": "protocol_failure",
                "malformed": "protocol_failure",
                "eof": "unexpected_eof",
                "reset": "connection_reset",
            }[failure]
        )
        assert rig.provider.get_latest_snapshot("one") is retained
        assert rig.provider.get_history("one") == history
        rig.wait(
            lambda: rig.provider.get_agent("two").agent.last_heartbeat_at is not None
        )
        assert rig.provider.get_agent_status("two") == "ONLINE"
    finally:
        sock.close()
        client.stop()


def test_no_events_for_unregistered_or_failed_ack(rig, monkeypatch):
    with socket.create_connection(rig.server.address) as sock:
        send_message(sock, message("heartbeat", "one"))
        assert recv_message(sock, time.monotonic() + 1)["type"] == "error"
    original = rig.server._send

    def fail(sock, kind, *args):
        if kind == "register_ack":
            raise BrokenPipeError("ACK failed")
        original(sock, kind, *args)

    monkeypatch.setattr(rig.server, "_send", fail)
    with pytest.raises(EOFError), socket.create_connection(rig.server.address) as sock:
        send_message(
            sock,
            message(
                "register",
                "one",
                {
                    "agent_name": "One",
                    "hostname": "host",
                    "schema_version": 1,
                },
            ),
        )
        recv_message(sock, time.monotonic() + 1)
    assert not rig.events
    assert rig.provider.get_summary().offline_agents == 2


@pytest.mark.parametrize(
    "stage",
    [
        EventType.REGISTERED,
        EventType.HEARTBEAT,
        EventType.METRICS,
        EventType.DISCONNECTED,
    ],
)
def test_callback_error_isolation_and_classification(rig, stage):
    original = rig.server.on_event
    failed = threading.Event()

    def callback(event):
        original(event)
        if event.agent_id == "one" and event.kind == stage:
            failed.set()
            raise OSError("Application I/O exception, not a transport error")

    rig.server.on_event = callback
    with rig.raw("two") as other:
        sock = socket.create_connection(rig.server.address)
        try:
            send_message(
                sock,
                message(
                    "register",
                    "one",
                    {
                        "agent_name": "One",
                        "hostname": "host",
                        "schema_version": 1,
                    },
                ),
            )
            recv_message(sock, time.monotonic() + 2)
            if stage != EventType.REGISTERED:
                if stage == EventType.METRICS:
                    rig.metrics(sock)
                else:
                    send_message(
                        sock,
                        message(
                            str(stage).replace("disconnected", "disconnect"), "one"
                        ),
                    )
            assert failed.wait(2)
            rig.wait(lambda: rig.provider.get_agent_status("one") == "OFFLINE")
            send_message(other, message("heartbeat", "two"))
            recv_message(other, time.monotonic() + 1)
            assert rig.provider.get_agent_status("two") == "ONLINE"
        finally:
            sock.close()
    rig.server.stop()  # join before inspecting final callback counters
    assert rig.server.callback_errors == 1 and rig.server.protocol_errors == 0
    if stage != EventType.DISCONNECTED:
        assert (
            rig.provider.get_agent("one").agent.disconnect_reason == "callback_failure"
        )


def test_legacy_callback_mutation_cannot_change_stored_metrics(rig):
    mutated = threading.Event()

    def legacy(value):
        value["payload"]["cpu"]["usage_percent"] = 99
        mutated.set()

    rig.server.on_metrics = legacy
    with rig.raw() as sock:
        rig.metrics(sock)
        assert mutated.wait(2)
        assert rig.provider.get_agent("one").cpu_percent == 12.5


def test_delayed_old_disconnect_cannot_offline_new_session(rig):
    entered, release = threading.Event(), threading.Event()
    original = rig.server.on_event
    first = rig.raw()
    old_id = rig.provider.get_agent("one").agent.session_id

    def delayed(event):
        if event.kind == EventType.DISCONNECTED and event.session_id == old_id:
            entered.set()
            assert release.wait(3)
        original(event)

    rig.server.on_event = delayed
    try:
        first.close()
        assert entered.wait(2)
        with rig.raw() as new:
            rig.wait(lambda: rig.provider.get_agent("one").agent.session_id != old_id)
            rig.metrics(new)
            release.set()
            rig.wait(
                lambda: any(
                    e.kind == EventType.DISCONNECTED and e.session_id == old_id
                    for e in rig.events
                )
            )
            assert rig.provider.get_agent_status("one") == "ONLINE"
            assert rig.provider.get_latest_snapshot("one").session_id != old_id
    finally:
        release.set()
        first.close()


def test_two_real_collectors_admin_restart_and_cleanup():
    process = psutil.Process()
    baseline_fds = process.num_fds()
    baseline_threads = {t.ident for t in threading.enumerate()}
    rig = Rig(stale=2)
    cfg = replace(rig.config, port=rig.server.address[1])
    clients = [
        TCPClient(cfg, identity, identity).start() for identity in ("one", "two")
    ]
    stops = [threading.Event(), threading.Event()]
    collectors = [
        SystemMetricsCollector(identity, identity, 0.1) for identity in ("one", "two")
    ]
    workers = [
        threading.Thread(target=c.run, args=(client.submit, stop))
        for c, client, stop in zip(collectors, clients, stops)
    ]
    for worker in workers:
        worker.start()
    try:
        rig.wait(
            lambda: all(
                a.agent.snapshots_received >= 3 for a in rig.provider.list_agents()
            )
        )
        assert rig.provider.get_summary().online_agents == 2
        old_sessions = [a.agent.session_id for a in rig.provider.list_agents()]
        assert all(
            rig.provider.get_latest_snapshot(i).snapshot["processes"]["items"]
            for i in ("one", "two")
        )
        rig.close()
        assert all(
            a.agent.disconnect_reason == "admin_shutdown"
            for a in rig.provider.list_agents()
        )
        # A new Admin process owns an entirely new registry/store/history.
        rig.manager = MultiAgentManager(
            (HostConfig("one", "One"), HostConfig("two", "Two")), MonitorConfig(4, 2)
        )
        rig.provider = DataProvider(rig.manager)
        assert rig.provider.get_summary().agents_without_metrics == 2
        rig.server = TCPServer(cfg, rig.manager.allowed_ids, on_event=rig.event).start()
        rig.wait(
            lambda: all(
                a.agent.snapshots_received >= 3 for a in rig.provider.list_agents()
            )
        )
        assert all(
            a.agent.session_id != old
            for a, old in zip(rig.provider.list_agents(), old_sessions)
        )
        assert all(c.attempts >= 2 for c in clients)
        stops[0].set()
        workers[0].join(2)
        clients[0].stop()
        rig.wait(lambda: rig.provider.get_agent_status("one") == "OFFLINE")
        retained = rig.provider.get_latest_snapshot("one")
        count = rig.provider.get_agent("two").agent.snapshots_received
        rig.wait(
            lambda: rig.provider.get_agent("two").agent.snapshots_received >= count + 2
        )
        assert rig.provider.get_latest_snapshot("one") is retained
        assert rig.provider.get_agent("one").stale
    finally:
        for stop in stops:
            stop.set()
        for worker in workers:
            worker.join(3)
            assert not worker.is_alive()
        for client in clients:
            client.stop()
            assert not client.thread.is_alive()
        rig.close()
    assert {t.ident for t in threading.enumerate()} == baseline_threads
    assert process.num_fds() == baseline_fds


def test_shutdown_tracks_worker_until_thread_exit(rig, monkeypatch):
    from network_monitor.admin import server as module

    entered, release = threading.Event(), threading.Event()
    original = module.logger.info

    def log(text, *args):
        if text == "Agent disconnected: %s" and args == ("one",):
            entered.set()
            assert release.wait(3)
        original(text, *args)

    monkeypatch.setattr(module.logger, "info", log)
    sock = rig.raw()
    sock.close()
    try:
        assert entered.wait(2)
        # A worker doing final cleanup must remain joinable even after its session
        # and application state are gone. The Phase 03 early pop lost this thread.
        with rig.server.lock:
            assert any(worker.is_alive() for worker in rig.server.workers.values())
    finally:
        release.set()
    rig.close()


def test_old_disconnect_timestamp_can_exceed_new_registration(rig, monkeypatch):
    ready, created, disconnected = (
        threading.Event(),
        threading.Event(),
        threading.Event(),
    )
    old = rig.raw()
    old_id = rig.provider.get_agent("one").agent.session_id
    original_emit = rig.server._emit
    original_event = rig.server.on_event

    def emit(kind, identity, session_id, *args, **kwargs):
        if kind == EventType.DISCONNECTED and session_id == old_id:
            ready.set()
            assert created.wait(3)
            original_emit(kind, identity, session_id, *args, **kwargs)
            disconnected.set()
        else:
            original_emit(kind, identity, session_id, *args, **kwargs)

    def callback(event):
        if event.kind == EventType.REGISTERED and event.session_id != old_id:
            created.set()
            assert disconnected.wait(3)
        original_event(event)

    monkeypatch.setattr(rig.server, "_emit", emit)
    rig.server.on_event = callback
    try:
        old.close()
        assert ready.wait(2)
        with rig.raw() as new:
            new_id = rig.provider.get_agent("one").agent.session_id
            assert new_id != old_id
            rig.metrics(new)
            events = list(rig.events)
            old_disconnect = next(
                e
                for e in events
                if e.kind == EventType.DISCONNECTED and e.session_id == old_id
            )
            new_registration = next(
                e
                for e in events
                if e.kind == EventType.REGISTERED and e.session_id == new_id
            )
            assert old_disconnect.monotonic_at > new_registration.monotonic_at
            assert events.index(old_disconnect) < events.index(new_registration)
            assert rig.provider.get_agent_status("one") == "ONLINE"
    finally:
        created.set()
        disconnected.set()
        old.close()


@pytest.mark.parametrize("error", [OSError, TimeoutError])
def test_ack_io_failure_is_not_heartbeat_expiry(rig, monkeypatch, error):
    original = rig.server._send

    def send(sock, kind, *args):
        if kind == "heartbeat_ack":
            raise error("ACK I/O failed before heartbeat deadline")
        return original(sock, kind, *args)

    monkeypatch.setattr(rig.server, "_send", send)
    with rig.raw() as sock:
        send_message(sock, message("heartbeat", "one"))
        rig.wait(lambda: rig.provider.get_agent_status("one") == "OFFLINE")
        assert (
            rig.provider.get_agent("one").agent.disconnect_reason == "connection_error"
        )
        assert rig.server.callback_errors == rig.server.protocol_errors == 0
