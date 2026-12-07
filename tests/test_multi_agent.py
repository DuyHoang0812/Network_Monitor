"""Application invariants with explicit clocks and synchronized concurrent readers."""

import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import FrozenInstanceError, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from network_monitor.admin.diagnostics import render_status
from network_monitor.admin.manager import MultiAgentManager
from network_monitor.admin.models import AgentStatus
from network_monitor.admin.provider import DataProvider
from network_monitor.common.config import (
    HostConfig,
    MonitorConfig,
    load_host_configs,
    load_hosts,
    load_monitor_config,
)
from network_monitor.common.events import SessionEvent
from network_monitor.common.models import (
    DiskPartitionMetrics,
    ProcessInfo,
    SystemMetricsSnapshot,
)
from network_monitor.common.protocol import message

STAMP = datetime(2026, 12, 6, tzinfo=UTC)


def event(kind="registered", identity="one", session="a", tick=100, payload=None):
    envelope = None
    if kind == "registered":
        envelope = message(
            "register",
            identity,
            {
                "schema_version": 1,
                "agent_name": "Reported",
                "hostname": "vm-host",
            },
        )
    elif kind == "metrics":
        envelope = message("metrics", identity, payload or snapshot(identity))
    return SessionEvent(
        kind,
        identity,
        session,
        STAMP + timedelta(seconds=tick),
        tick,
        envelope,
        "heartbeat_timeout" if kind == "disconnected" else None,
    )


def snapshot(identity="one", timestamp="2026-12-06T00:00:00Z"):
    s = SystemMetricsSnapshot(identity, "Reported", timestamp)
    s.cpu.usage_percent = 12.5
    s.cpu.per_core_percent = [10.0, 15.0]
    s.cpu.load_average_1m, s.cpu.load_average_5m, s.cpu.load_average_15m = 1, 2, 3
    s.memory.ram.usage_percent = 35.0
    s.memory.swap.usage_percent = 0.0
    s.disk.io.read_speed_bps, s.disk.io.write_speed_bps = 100.0, 200.0
    s.disk.partitions = [DiskPartitionMetrics("disk", "/", "ext4", usage_percent=20.0)]
    s.network.totals.download_speed_bps = 300.0
    s.network.totals.upload_speed_bps = 400.0
    s.processes.items = [ProcessInfo(i, name=f"proc-{i}") for i in range(30)]
    s.processes.total_processes = 30
    s.system.uptime_seconds = 1000.0
    s.collection_errors = {"cpu.frequency": "Unavailable"}
    return s.to_dict()


@pytest.fixture
def application(clock):
    manager = MultiAgentManager(
        (
            HostConfig("one", "Configured One", metadata={"tags": ["linux"]}),
            HostConfig("two", "Configured Two"),
            HostConfig("disabled", "Disabled", False),
        ),
        MonitorConfig(3, 5),
    )
    return manager, DataProvider(manager), clock


def test_registry_initial_state_order_and_names(application):
    manager, provider, _ = application
    rows = provider.list_agents()
    assert [row.agent.agent_id for row in rows] == ["one", "two"]
    assert manager.allowed_ids == {"one", "two"}
    assert all(
        row.agent.status == AgentStatus.OFFLINE and not row.metrics_available
        for row in rows
    )
    assert all(row.metrics_age is None and not row.stale for row in rows)
    assert provider.get_agent("one").agent.display_name == "Configured One"
    assert provider.get_agent_detail("one").latest is None
    assert provider.get_history("one") == ()
    summary = provider.get_summary()
    assert (
        summary.total_agents,
        summary.offline_agents,
        summary.agents_without_metrics,
    ) == (2, 2, 2)
    assert (
        summary.online_agents
        == summary.agents_with_metrics
        == summary.agents_with_stale_metrics
        == 0
    )
    assert not manager.on_event(event(identity="unknown"))
    assert not manager.on_event(event(identity="disabled"))
    with pytest.raises(ValueError, match="Duplicate"):
        MultiAgentManager((HostConfig("one", "One", False), HostConfig("one", "One")))


@pytest.mark.parametrize(
    "method",
    [
        "get_agent",
        "get_agent_detail",
        "get_latest_snapshot",
        "get_history",
        "get_agent_status",
    ],
)
def test_unknown_lookup(application, method):
    with pytest.raises(KeyError):
        getattr(application[1], method)("missing")


def test_registration_heartbeat_and_independent_metrics_times(application):
    manager, provider, clock = application
    registration = event()
    assert manager.on_event(registration)
    record = provider.get_agent("one").agent
    assert record.status == AgentStatus.ONLINE and record.session_id == "a"
    assert record.reported_name == "Reported" and record.hostname == "vm-host"
    assert (
        record.display_name == "Configured One"
        and record.connected_at == registration.occurred_at
    )
    assert not manager.on_event(registration)
    assert not manager.on_event(event(tick=101))  # repeated session, newer timestamp
    assert not provider.get_agent("one").metrics_available
    manager.on_event(event("heartbeat", tick=102))
    clock.now = 103
    manager.on_event(event("metrics", tick=103))
    row = provider.get_agent("one")
    assert row.agent.last_heartbeat_at == STAMP + timedelta(seconds=102)
    assert (
        row.agent.last_seen_at
        == row.last_metrics_received_at
        == STAMP + timedelta(seconds=103)
    )
    assert row.metrics_age == 0 and not row.stale
    clock.now = 108
    manager.on_event(event("heartbeat", tick=108))
    row = provider.get_agent("one")
    assert row.stale and row.agent.status == AgentStatus.ONLINE
    assert row.last_metrics_received_at == STAMP + timedelta(seconds=103)
    assert row.metrics_age == 5
    assert provider.get_summary().agents_with_stale_metrics == 1


def test_full_snapshot_history_scalars_and_isolation(application):
    manager, provider, clock = application
    manager.on_event(event())
    value = snapshot()
    received = event("metrics", tick=101, payload=value)
    value["processes"]["items"].clear()
    assert manager.on_event(received)
    clock.now = 102
    detail = provider.get_agent_detail("one")
    stored = detail.latest
    assert len(stored.snapshot["processes"]["items"]) == 30
    assert stored.snapshot["cpu"]["frequency_current_mhz"] is None
    assert stored.snapshot["collection_errors"]["cpu.frequency"] == "Unavailable"
    assert stored.agent_id == "one" and stored.session_id == "a"
    assert (
        stored.received_at == received.occurred_at and stored.received_monotonic == 101
    )
    assert stored.snapshot_timestamp == value["timestamp"]
    assert provider.get_latest_snapshot("one") is stored  # no per-read full copies
    row = detail.overview
    assert (
        row.cpu_percent,
        row.ram_percent,
        row.uptime_seconds,
        row.process_count,
    ) == (12.5, 35, 1000, 30)
    assert row.disk_partitions[0]["usage_percent"] == 20
    sample = detail.history[0]
    assert sample.per_core_percent == (10, 15)
    assert (sample.cpu_percent, sample.ram_percent, sample.swap_percent) == (
        12.5,
        35,
        0,
    )
    assert (
        sample.disk_read_bps,
        sample.disk_write_bps,
        sample.network_receive_bps,
        sample.network_transmit_bps,
    ) == (100, 200, 300, 400)
    assert (
        sample.load_average_1m,
        sample.load_average_5m,
        sample.load_average_15m,
    ) == (1, 2, 3)
    assert sample.received_at == stored.received_at
    assert not hasattr(sample, "snapshot") and not hasattr(sample, "processes")
    assert provider.get_latest_snapshot("two") is None
    with pytest.raises(TypeError):
        stored.snapshot["cpu"]["usage_percent"] = 99
    with pytest.raises(TypeError):
        stored.snapshot["processes"]["items"][0]["pid"] = 99
    with pytest.raises(TypeError):
        row.agent.metadata["tags"] = ()
    with pytest.raises(FrozenInstanceError):
        sample.cpu_percent = 0
    with pytest.raises(FrozenInstanceError):
        row.agent.status = AgentStatus.OFFLINE
    assert row.agent.metadata["tags"] == ("linux",)


def test_retention_reconnect_and_delayed_events(application):
    manager, provider, clock = application
    manager.on_event(event())
    manager.on_event(event("metrics", tick=101))
    disconnected = event("disconnected", tick=102)
    assert manager.on_event(disconnected)
    assert not manager.on_event(disconnected)
    before = provider.get_agent_detail("one")
    assert before.overview.stale and before.overview.agent.session_id is None
    assert before.overview.agent.disconnect_reason == "heartbeat_timeout"
    assert before.overview.agent.disconnected_at == disconnected.occurred_at
    assert not manager.on_event(event("metrics", tick=103))
    assert not manager.on_event(event(tick=103))  # cannot revive retired session
    assert manager.on_event(event(session="b", tick=104))
    clock.now = 104
    assert provider.get_agent("one").stale
    assert provider.get_latest_snapshot("one") is before.latest
    for kind in ("heartbeat", "metrics", "disconnected"):
        assert not manager.on_event(event(kind, tick=105))
    assert not manager.on_event(event(session="ancient", tick=99))
    assert manager.on_event(event("metrics", session="b", tick=106))
    assert not provider.get_agent("one").stale
    history = provider.get_history("one")
    assert [s.session_id for s in history] == ["a", "b"]
    assert provider.get_agent("one").agent.registrations == 2
    assert len(provider.list_agents()) == 2


def test_new_registration_precedes_old_disconnect(application):
    manager, provider, _ = application
    manager.on_event(event())
    # Transport has released the old connection but its callback is delayed.
    assert manager.on_event(event(session="new", tick=102))
    assert not manager.on_event(event("disconnected", tick=103))
    assert provider.get_agent("one").agent.session_id == "new"
    assert provider.get_agent_status("one") == AgentStatus.ONLINE


def test_bounded_history_receive_order_nullable_and_independent_agents(application):
    manager, provider, clock = application
    for identity in ("one", "two"):
        manager.on_event(event(identity=identity))
    for i in range(8):
        p = snapshot(timestamp=f"2026-12-0{8 - i}T00:00:00Z")
        manager.on_event(event("metrics", tick=101 + i, payload=p))
    history = provider.get_history("one")
    assert [s.received_monotonic for s in history] == [106, 107, 108]
    assert history[0].snapshot_timestamp > history[-1].snapshot_timestamp
    p = SystemMetricsSnapshot("two", "Two", "2026-12-06T00:00:00Z").to_dict()
    manager.on_event(event("metrics", "two", tick=109, payload=p))
    clock.now = 109
    assert len(provider.get_history("two")) == 1
    sample = provider.get_history("two")[0]
    assert sample.cpu_percent is sample.per_core_percent is sample.disk_read_bps is None
    assert provider.get_agent("two").cpu_percent is None
    assert provider.get_agent("one").agent.snapshots_received == 8
    manager.on_event(event("disconnected", tick=110))
    clock.now = 200
    assert provider.get_history("one") == history  # no fake offline samples


def test_bad_context_and_old_event_do_not_change_revision(application):
    manager, provider, _ = application
    manager.on_event(event())
    manager.on_event(event("heartbeat", tick=103))
    before = provider.get_overview().revision
    assert not manager.on_event(event("heartbeat", tick=102))
    assert not manager.on_event(event(session="b", tick=99))
    assert not manager.on_event(replace(event("metrics", tick=104), agent_id="two"))
    assert not manager.on_event(replace(event("heartbeat", tick=104), kind="invalid"))
    assert provider.get_overview().revision == before


def test_concurrent_read_write_and_session_ownership():
    manager = MultiAgentManager(
        (HostConfig("one", "One"), HostConfig("two", "Two")), MonitorConfig(7)
    )
    provider = DataProvider(manager)
    barrier = threading.Barrier(4)

    def writer(identity):
        barrier.wait(timeout=3)
        for i in range(100):
            session = str(i)
            base = 100 + 4 * i
            manager.on_event(event(identity=identity, session=session, tick=base))
            manager.on_event(event("metrics", identity, session, base + 1))
            assert not manager.on_event(event("metrics", identity, "retired", base + 2))
            manager.on_event(event("disconnected", identity, session, base + 3))

    def reader():
        barrier.wait(timeout=3)
        for _ in range(250):
            view = provider.get_overview()
            assert view.summary.online_agents + view.summary.offline_agents == 2
            for identity in ("one", "two"):
                detail = provider.get_agent_detail(identity)
                assert len(detail.history) <= 7
                if detail.latest is not None:
                    assert (
                        detail.history[-1].received_monotonic
                        == detail.latest.received_monotonic
                    )
                    assert detail.history[-1].session_id == detail.latest.session_id
                    assert detail.latest.agent_id == identity

    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(writer, identity) for identity in ("one", "two")]
        futures += [pool.submit(reader), pool.submit(reader)]
        for future in futures:
            future.result(timeout=15)
    assert provider.get_summary().offline_agents == 2
    assert all(a.agent.snapshots_received == 100 for a in provider.list_agents())


@pytest.mark.parametrize("value", [0, -1, True, 1.5, "120", None])
def test_history_size_validation(value):
    with pytest.raises(ValueError, match="history_size"):
        MonitorConfig(history_size=value)


@pytest.mark.parametrize("value", [0, -1, True, float("inf"), float("nan"), "5", None])
def test_freshness_validation(value):
    with pytest.raises(ValueError, match="metrics_stale_after"):
        MonitorConfig(metrics_stale_after=value)


def test_config_loaders_preserve_metadata_and_defaults(tmp_path):
    assert load_monitor_config(Path("config/admin.toml")) == MonitorConfig()
    path = tmp_path / "hosts.toml"
    path.write_text(
        '[[hosts]]\nid="two"\nname="Two"\ntags=["linux"]\n[[hosts]]\nid="one"\nenabled=false'
    )
    hosts = load_host_configs(path)
    assert [h.agent_id for h in hosts] == ["two", "one"]
    assert hosts[0].metadata["tags"] == ("linux",)
    assert hosts[1].name == "one" and not hosts[1].enabled
    assert load_hosts(path) == {"two"}
    path.write_text("[monitor]\nhistory_size=2\nmetrics_stale_after=7.5")
    assert load_monitor_config(path) == MonitorConfig(2, 7.5)


@pytest.mark.parametrize(
    "text",
    [
        '[[hosts]]\nid="x"\nenabled=false\n[[hosts]]\nid="x"',
        '[[hosts]]\nid="x"\nname=""',
        "hosts=[1]",
    ],
)
def test_hosts_invalid_and_disabled_duplicate_regression(tmp_path, text):
    path = tmp_path / "hosts.toml"
    path.write_text(text)
    with pytest.raises((ValueError, TypeError)):
        load_host_configs(path)


@pytest.mark.parametrize("args", [("", "Name"), ("id", ""), ("id", "Name", "yes")])
def test_host_constructor_validation(args):
    with pytest.raises(ValueError):
        HostConfig(*args)


def test_diagnostic_states_and_terminal_escape(application):
    manager, provider, clock = application
    text = render_status(provider.get_overview())
    assert "Offline: 2" in text and "NOT AVAILABLE" in text and "Never" in text
    manager.on_event(event())
    manager.on_event(event("metrics", tick=101))
    clock.now = 102
    text = render_status(provider.get_overview())
    assert "FRESH" in text and "12.5%" in text and "1.0s ago" in text
    manager.on_event(event("disconnected", tick=103))
    assert "STALE" in render_status(provider.get_overview())
    other = DataProvider(MultiAgentManager((HostConfig("bad\x1b[2J", "line\nname"),)))
    text = render_status(other.get_overview())
    assert "\x1b" not in text and "line?name" in text


def test_metrics_prepared_before_reconnect_cannot_commit_after_it(
    application, monkeypatch
):
    from network_monitor.admin.models import HistorySample

    manager, provider, _ = application
    manager.on_event(event())
    entered, release = threading.Event(), threading.Event()
    original = HistorySample.from_snapshot

    def prepare(stored):
        if stored.session_id == "a":
            entered.set()
            assert release.wait(3)
        return original(stored)

    monkeypatch.setattr(HistorySample, "from_snapshot", prepare)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(manager.on_event, event("metrics", tick=101))
        try:
            assert entered.wait(2)
            manager.on_event(event("disconnected", tick=102))
            manager.on_event(event(session="b", tick=103))
            manager.on_event(event("metrics", session="b", tick=104))
        finally:
            release.set()
        assert not pending.result(timeout=2)
    assert provider.get_latest_snapshot("one").session_id == "b"
    assert [s.session_id for s in provider.get_history("one")] == ["b"]


def test_empty_registry():
    view = DataProvider(MultiAgentManager(())).get_overview()
    assert view.agents == ()
    assert view.summary.total_agents == view.summary.online_agents == 0


def test_new_registration_received_before_late_old_disconnect_is_still_accepted(
    application,
):
    manager, provider, _ = application
    assert manager.on_event(event())
    new_registration = event(session="new", tick=102)
    # Transport released the old socket. The new registration event was created,
    # then preempted before application delivery. Old cleanup creates/delivers its
    # disconnect later, but before the new callback resumes: no global event order.
    assert manager.on_event(event("disconnected", tick=103))
    assert manager.on_event(new_registration)
    assert provider.get_agent_status("one") == "ONLINE"
    assert provider.get_agent("one").agent.session_id == "new"
    assert manager.on_event(event("metrics", session="new", tick=104))
