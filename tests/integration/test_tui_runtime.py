"""Two real loopback sessions through TCPServer, manager, provider and Textual."""

import asyncio
import socket
import threading
import time

from network_monitor.admin.manager import MultiAgentManager
from network_monitor.admin.provider import DataProvider
from network_monitor.admin.server import TCPServer
from network_monitor.common.config import ConnectionConfig, HostConfig
from network_monitor.common.models import SystemMetricsSnapshot
from network_monitor.common.protocol import message, recv_message, send_message
from network_monitor.tui.app import NetworkMonitorApp


def test_two_agents_disconnect_reconnect_and_cleanup():
    baseline = {t.ident for t in threading.enumerate()}
    manager = MultiAgentManager((HostConfig("one", "One"), HostConfig("two", "Two")))
    provider = DataProvider(manager)
    server = TCPServer(
        ConnectionConfig(heartbeat_timeout=30),
        manager.allowed_ids,
        on_event=manager.on_event,
    ).start(port=0)
    sockets = []

    def connect(identity):
        sock = socket.create_connection(server.address, timeout=2)
        sockets.append(sock)
        send_message(
            sock,
            message(
                "register",
                identity,
                {"schema_version": 1, "agent_name": identity, "hostname": "loopback"},
            ),
        )
        assert recv_message(sock, time.monotonic() + 2)["payload"]["accepted"]
        return sock

    async def wait_for(predicate):
        async with asyncio.timeout(3):
            while not predicate():
                await asyncio.sleep(0.01)

    async def run():
        app = NetworkMonitorApp(provider, 0.05)
        async with app.run_test(size=(80, 24)) as pilot:
            screen = app.screen
            for identity, cpu in (("one", 12.5), ("two", 25)):
                sock = connect(identity)
                snap = SystemMetricsSnapshot(identity, identity, "2026-12-07T00:00:00Z")
                snap.cpu.usage_percent = cpu
                send_message(sock, message("metrics", identity, snap.to_dict()))
            await wait_for(lambda: screen.items_by_id["two"].row.cpu_percent == 25)
            assert screen.items_by_id["one"].row.cpu_percent == 12.5
            send_message(sockets[0], message("disconnect", "one"))
            await wait_for(
                lambda: screen.items_by_id["one"].row.agent.status == "OFFLINE"
            )
            assert screen.items_by_id["one"].row.stale
            assert screen.items_by_id["one"].row.cpu_percent == 12.5
            sock = connect("one")
            await wait_for(
                lambda: screen.items_by_id["one"].row.agent.status == "ONLINE"
            )
            assert screen.items_by_id["one"].row.stale
            snap = SystemMetricsSnapshot("one", "one", "2026-12-07T00:00:00Z")
            snap.cpu.usage_percent = 13
            send_message(sock, message("metrics", "one", snap.to_dict()))
            await wait_for(lambda: screen.items_by_id["one"].row.cpu_percent == 13)
            assert not screen.items_by_id["one"].row.stale
            thread = server.thread
            await pilot.press("enter", "q")
            assert server.thread is thread and thread.is_alive()
            await pilot.press("q")

    try:
        asyncio.run(run())
    finally:
        for sock in sockets:
            sock.close()
        server.stop()
    assert not server.thread.is_alive() and not server.workers
    assert server.listener.fileno() == -1
    assert {t.ident for t in threading.enumerate()} == baseline
