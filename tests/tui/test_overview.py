"""Deterministic presentation tests against the real provider and manager."""

import asyncio
from datetime import UTC, datetime

import pytest
from textual.widgets import ListView, Static

from network_monitor.admin.manager import MultiAgentManager
from network_monitor.admin.provider import DataProvider
from network_monitor.common.config import HostConfig
from network_monitor.common.events import SessionEvent
from network_monitor.common.models import SystemMetricsSnapshot
from network_monitor.common.protocol import message
from network_monitor.tui.app import (
    DetailScreen,
    NetworkMonitorApp,
    OverviewScreen,
    ServerItem,
)


def emit(manager, kind, identity="one", session="a", tick=100):
    payload = {"schema_version": 1, "agent_name": identity, "hostname": "host"}
    if kind == "metrics":
        snapshot = SystemMetricsSnapshot(identity, identity, "2026-12-07T00:00:00Z")
        snapshot.cpu.usage_percent = 12.4
        snapshot.memory.ram.usage_percent = 0
        payload = snapshot.to_dict()
    envelope = (
        message("register" if kind == "registered" else kind, identity, payload)
        if kind != "disconnected"
        else None
    )
    manager.on_event(
        SessionEvent(kind, identity, session, datetime.now(UTC), tick, envelope)
    )


def rendered(item):
    return item.content.render().plain


@pytest.mark.parametrize("size", [(80, 24), (100, 30), (120, 40), (160, 50)])
def test_navigation_refresh_resize_and_retention(size, monkeypatch):
    async def run():
        now = [100.0]
        # Patch only manager's clock, leaving Textual's scheduling clock untouched.
        from types import SimpleNamespace

        import network_monitor.admin.manager as module

        monkeypatch.setattr(module, "time", SimpleNamespace(monotonic=lambda: now[0]))
        manager = MultiAgentManager(
            (HostConfig("one", "One"), HostConfig("two", "Two"))
        )
        app = NetworkMonitorApp(DataProvider(manager), 3600)
        async with app.run_test(size=size) as pilot:
            screen = app.screen
            assert isinstance(screen, OverviewScreen)
            assert list(screen.items_by_id) == ["one", "two"]
            assert screen.selected_agent_id == "one"
            first = screen.items_by_id["one"]
            assert "OFFLINE" in rendered(first) and "NOT AVAILABLE" in rendered(first)
            assert "CPU: N/A" in rendered(first)
            await pilot.press("up", "down", "down")
            assert screen.selected_agent_id == "two"
            await pilot.press("enter")
            assert isinstance(app.screen, DetailScreen) and app.screen.agent_id == "two"
            await pilot.press("q")
            assert app.screen is screen and screen.selected_agent_id == "two"
            emit(manager, "registered")
            screen.refresh_overview()
            assert "ONLINE" in rendered(first) and "NOT AVAILABLE" in rendered(first)
            emit(manager, "metrics")
            screen.refresh_overview()
            assert "12.4%" in rendered(first) and "RAM: 0.0%" in rendered(first)
            assert "FRESH" in rendered(first)
            revision = app.provider.get_overview().revision
            now[0] = 106
            screen.refresh_overview()
            assert app.provider.get_overview().revision == revision
            assert "STALE" in rendered(first) and "6.0s ago" in rendered(first)
            emit(manager, "disconnected", tick=107)
            screen.refresh_overview()
            assert "OFFLINE" in rendered(first) and "12.4%" in rendered(first)
            emit(manager, "registered", session="b", tick=108)
            screen.refresh_overview()
            assert "ONLINE" in rendered(first) and "STALE" in rendered(first)
            emit(manager, "metrics", session="b", tick=109)
            screen.refresh_overview()
            assert "FRESH" in rendered(first)
            assert "Online: 1" in screen.query_one("#summary", Static).render().plain
            assert screen.items_by_id["one"] is first
            assert screen.selected_agent_id == "two"
            await pilot.resize_terminal(80, 24)
            await pilot.press("q")
            assert not app.is_running

    asyncio.run(run())


def test_empty_and_ctrl_c():
    async def run():
        app = NetworkMonitorApp(DataProvider(MultiAgentManager(())))
        async with app.run_test() as pilot:
            assert app.screen.selected_agent_id is None
            assert app.screen.query_one("#empty").display
            await pilot.press("up", "down", "enter")
            assert isinstance(app.screen, OverviewScreen)
            await pilot.press("ctrl+c")
            assert not app.is_running

    asyncio.run(run())


def test_many_agents_scroll_and_timer():
    async def run():
        provider = DataProvider(
            MultiAgentManager(
                tuple(HostConfig(str(i), f"Server {i}") for i in range(25))
            )
        )
        app = NetworkMonitorApp(provider, 0.02)
        async with app.run_test(size=(80, 24)) as pilot:
            screen = app.screen
            items = tuple(screen.query(ServerItem))
            await pilot.press(*(["down"] * 24))
            await pilot.pause()
            servers = screen.query_one(ListView)
            assert screen.selected_agent_id == "24"
            assert servers.scroll_y > 0
            scroll = servers.scroll_y
            screen.refresh_overview()
            await pilot.pause()
            assert tuple(screen.query(ServerItem)) == items
            assert servers.scroll_y == scroll
            assert items[-1].region.overlaps(servers.scrollable_content_region)
            timer = screen.refresh_timer
            await pilot.press("q")
        assert timer._task is None or timer._task.done()

    asyncio.run(run())
