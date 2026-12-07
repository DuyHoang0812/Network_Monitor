"""Focused dashboard tests using real Manager/Provider and Textual Pilot."""

import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from network_monitor.admin.manager import MultiAgentManager
from network_monitor.admin.provider import DataProvider
from network_monitor.common.config import HostConfig
from network_monitor.common.events import SessionEvent
from network_monitor.common.models import (
    CPUMetrics,
    DiskIOMetrics,
    DiskPartitionMetrics,
    NetworkInterfaceMetrics,
    NetworkTotals,
    ProcessInfo,
    RAMMetrics,
    SwapMetrics,
    SystemMetricsSnapshot,
)
from network_monitor.common.protocol import message
from network_monitor.tui.app import DetailScreen, NetworkMonitorApp
from network_monitor.tui.widgets.charts import HistoryChart
from network_monitor.tui.widgets.processes import ordered_processes


def snapshot(identity="one", cores=8):
    result = SystemMetricsSnapshot(identity, identity, "2026-12-07T00:00:00Z")
    result.system.hostname = f"{identity}-host"
    result.system.os_name = "Ubuntu"
    result.system.kernel_version = "6.test"
    result.system.uptime_seconds = 187200
    result.cpu = CPUMetrics(
        32.4, list(range(cores)), 4, cores, 3600, load_average_1m=1.2
    )
    result.memory.ram = RAMMetrics(8192, 2048, 6144, 4096, 1024, usage_percent=25)
    result.memory.swap = SwapMetrics(4096, 1024, 3072, 25)
    result.disk.partitions = [
        DiskPartitionMetrics("/dev/boot", "/boot", "vfat", 1024, 128, 896, 12.5),
        DiskPartitionMetrics("/dev/root", "/", "xfs", 8192, 4096, 4000, 50),
    ]
    result.disk.io = DiskIOMetrics(
        2048, 4096, read_speed_bps=1024, write_speed_bps=2048
    )
    result.network.interfaces = [
        NetworkInterfaceMetrics(
            "ens-test",
            ipv4_addresses=["10.0.2.15"],
            is_up=True,
            link_speed_mbps=1000,
            bytes_received=8192,
            download_speed_bps=1024,
            upload_speed_bps=0,
        ),
        NetworkInterfaceMetrics("vpn-test", is_up=False),
    ]
    result.network.totals = NetworkTotals(4096, 8192, 0, 1024)
    result.processes.items = [
        ProcessInfo(
            1,
            name="[red]literal\x1b",
            username="root",
            cpu_percent=150,
            memory_percent=1,
            create_time=1,
        ),
        ProcessInfo(2, name="worker", cpu_percent=20, memory_percent=10, create_time=2),
        ProcessInfo(3, name="unknown"),
    ]
    return result


def emit(manager, kind, tick=100, session="a", snap=None, identity="one"):
    payload = (
        snap.to_dict()
        if snap
        else {
            "schema_version": 1,
            "agent_name": identity,
            "hostname": f"{identity}-host",
        }
    )
    envelope = (
        None
        if kind == "disconnected"
        else message("register" if kind == "registered" else kind, identity, payload)
    )
    assert manager.on_event(
        SessionEvent(kind, identity, session, datetime.now(UTC), tick, envelope)
    )


def plain(widget):
    return widget.render().plain


@pytest.mark.parametrize("size", [(120, 40), (80, 24)])
def test_resources_navigation_resize_and_history(size):
    async def run():
        manager = MultiAgentManager(
            (HostConfig("one", "Configured One"), HostConfig("two", "Two"))
        )
        emit(manager, "registered")
        snap = snapshot(cores=64)
        emit(manager, "metrics", snap=snap)
        app = NetworkMonitorApp(DataProvider(manager), 3600)
        async with app.run_test(size=size) as pilot:
            overview = app.screen
            await pilot.press("enter")
            screen = app.screen
            assert isinstance(screen, DetailScreen)
            assert "Configured One" in plain(screen.query_one("#detail-identity"))
            assert "one-host" in plain(screen.query_one("#detail-identity"))
            assert "C63" in plain(screen.cpu.stats)
            assert "3.60 GHz" in plain(
                screen.cpu.stats
            ) and "1.20 / N/A / N/A" in plain(screen.cpu.stats)
            assert "Available" in plain(
                screen.memory.stats
            ) and "Swap free: 3.00 KiB" in plain(screen.memory.stats)
            assert plain(screen.disk.stats).index("/  xfs") < plain(
                screen.disk.stats
            ).index("/boot")
            assert "Read 1.0 KiB/s" in plain(screen.disk.stats)
            assert "All (aggregate)" in plain(screen.network.stats)
            chart = screen.query_one("#cpu-history", HistoryChart)
            assert len(chart.history) == 1
            assert "CPU history" in plain(chart)
            await pilot.press("right")
            assert screen.network.selected_interface == "ens-test"
            assert "10.0.2.15" in plain(screen.network.stats)
            assert "8.0 Kibit/s" in plain(screen.network.stats)
            assert "aggregate" in plain(screen.query_one("#network-history"))
            await pilot.resize_terminal(80, 24)
            await pilot.resize_terminal(120, 40)
            assert screen.network.selected_interface == "ens-test"
            assert screen.cpu.region.bottom <= screen.memory.region.y
            assert screen.memory.region.right <= screen.disk.region.x
            assert screen.disk.region.bottom <= screen.network.region.y
            await pilot.press("p")
            table = screen.processes.table
            assert table.row_count == 3 and table.get_row_at(0)[0] == 1
            assert table.get_row_at(0)[1].plain == "[red]literal?"
            assert table.get_row_at(0)[3].plain == "150.0%"
            await pilot.press("m")
            assert table.get_row_at(0)[0] == 2
            await pilot.press("c", "p", "left")
            assert screen.network.selected_interface is None
            timer = screen.refresh_timer
            await pilot.press("q")
            assert app.screen is overview and overview.selected_agent_id == "one"
            await pilot.pause()
            assert timer._task is None or timer._task.done()

    asyncio.run(run())


def test_refresh_freshness_retention_reconnect_and_isolation(monkeypatch):
    import network_monitor.admin.manager as module

    now = [100.0]
    monkeypatch.setattr(module, "time", SimpleNamespace(monotonic=lambda: now[0]))

    async def run():
        manager = MultiAgentManager(
            (HostConfig("one", "One"), HostConfig("two", "Two"))
        )
        provider = DataProvider(manager)
        app = NetworkMonitorApp(provider, 0.05)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.press("enter")
            screen = app.screen
            assert "NOT AVAILABLE" in plain(screen.query_one("#detail-identity"))
            assert "CPU N/A" in plain(screen.cpu.stats)
            emit(manager, "registered")
            await pilot.pause(0.1)
            assert "ONLINE" in plain(screen.query_one("#detail-identity"))
            snap = snapshot()
            emit(manager, "metrics", snap=snap)
            await pilot.pause(0.1)
            assert "32.4%" in plain(screen.cpu.stats)
            widgets = tuple(screen.query("*"))
            now[0] = 106
            await pilot.pause(0.1)
            assert "STALE" in plain(screen.query_one("#detail-identity"))
            assert "6.0s ago" in plain(screen.query_one("#detail-identity"))
            emit(manager, "disconnected", tick=107)
            await pilot.pause(0.1)
            assert "OFFLINE" in plain(screen.query_one("#detail-identity"))
            assert "32.4%" in plain(screen.cpu.stats)
            emit(manager, "registered", tick=108, session="b")
            screen.refresh_detail()
            assert "STALE" in plain(screen.query_one("#detail-identity"))
            now[0] = 109
            snap.cpu.usage_percent = 77
            emit(manager, "metrics", tick=109, session="b", snap=snap)
            await pilot.pause(0.1)
            assert "FRESH" in plain(screen.query_one("#detail-identity"))
            assert "77.0%" in plain(screen.cpu.stats)
            assert tuple(screen.query("*")) == widgets
            history = provider.get_history("one")
            screen.refresh_detail()
            assert provider.get_history("one") == history
            assert [s.session_id for s in history] == ["a", "b"]
            await pilot.press("p")
            snap.cpu.usage_percent = 78
            emit(manager, "metrics", tick=110, session="b", snap=snap)
            await pilot.pause(0.1)
            assert len(provider.get_history("one")) == 3
            await pilot.press("q", "down", "enter")
            assert app.screen.agent_id == "two"
            assert "CPU N/A" in plain(app.screen.cpu.stats)
            snap.cpu.usage_percent = 79
            emit(manager, "metrics", tick=111, session="b", snap=snap)
            await pilot.press("q", "up", "enter")
            assert "79.0%" in plain(app.screen.cpu.stats)
            assert len(app.screen.query_one("#cpu-history").history) == 4
            await pilot.press("p", "q")
            assert app.screen.selected_agent_id == "one"

    asyncio.run(run())


def test_resource_missing_fields_interfaces_and_scroll():
    async def run():
        manager = MultiAgentManager((HostConfig("one", "One"),))
        emit(manager, "registered")
        snap = snapshot()
        snap.memory.swap = SwapMetrics(total_bytes=0)
        snap.memory.ram = RAMMetrics(total_bytes=0)
        snap.disk.partitions += [
            DiskPartitionMetrics("/dev/" + "a" * 70, f"/mount/{i}", "btrfs")
            for i in range(15)
        ]
        emit(manager, "metrics", snap=snap)
        app = NetworkMonitorApp(DataProvider(manager), 3600)
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.press("enter", "right")
            screen = app.screen
            assert "Swap: Disabled" in plain(screen.memory.stats)
            assert "Available N/A" in plain(screen.memory.stats)
            assert "/mount/14" in plain(screen.disk.stats)
            scroll = screen.disk.query_one("VerticalScroll")
            scroll.focus()
            await pilot.press("end")
            await pilot.pause()
            assert scroll.scroll_y > 0
            snap.network.interfaces.reverse()
            emit(manager, "metrics", tick=101, snap=snap)
            screen.refresh_detail()
            assert screen.network.selected_interface == "ens-test"
            snap.network.interfaces = [NetworkInterfaceMetrics("new")]
            emit(manager, "metrics", tick=102, snap=snap)
            screen.refresh_detail()
            assert screen.network.selected_interface is None
            await pilot.press("right")
            assert screen.network.selected_interface == "new"
            assert "IPv4: N/A" in plain(screen.network.stats)
            snap.network.interfaces = []
            emit(manager, "metrics", tick=103, snap=snap)
            screen.refresh_detail()
            await pilot.press("right", "left")
            assert screen.network.selected_interface is None

    asyncio.run(run())


def test_process_updates_selection_pid_reuse_and_empty():
    async def run():
        manager = MultiAgentManager((HostConfig("one", "One"),))
        emit(manager, "registered")
        snap = snapshot()
        snap.processes.items += [
            ProcessInfo(i, name=f"process-{i}", cpu_percent=0) for i in range(4, 100)
        ]
        emit(manager, "metrics", snap=snap)
        app = NetworkMonitorApp(DataProvider(manager), 3600)
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.press("enter", "p", "down")
            screen, table = app.screen, app.screen.processes.table
            assert table.row_count == 99
            selected = table.coordinate_to_cell_key(table.cursor_coordinate).row_key
            count = table._update_count
            screen.refresh_detail()
            assert table._update_count == count
            snap.processes.items[0].cpu_percent = 1
            snap.processes.items.append(ProcessInfo(100, name="new", cpu_percent=200))
            emit(manager, "metrics", tick=101, snap=snap)
            screen.refresh_detail()
            assert (
                table.coordinate_to_cell_key(table.cursor_coordinate).row_key
                == selected
            )
            assert table.get_row_at(0)[0] == 100
            await pilot.press("pagedown", "pagedown")
            await pilot.pause()
            assert table.scroll_y > 0
            snap.processes.items[1].create_time = 99
            snap.processes.items.pop(0)
            emit(manager, "metrics", tick=102, snap=snap)
            screen.refresh_detail()
            assert selected not in table.rows
            assert table.row_count == 99
            snap.processes.items = []
            emit(manager, "metrics", tick=103, snap=snap)
            screen.refresh_detail()
            assert table.row_count == 0
            assert "Processes: 0" in plain(screen.processes.summary)
            await pilot.press("q")

    asyncio.run(run())


def test_process_sort_missing_and_stable_ties():
    items = [
        {"pid": 3, "cpu_percent": None},
        {"pid": 2, "cpu_percent": 0},
        {"pid": 1, "cpu_percent": 0},
    ]
    assert [p["pid"] for p in ordered_processes(items)] == [1, 2, 3]
    assert items[0]["pid"] == 3
