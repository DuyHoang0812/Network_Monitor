import socket
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from network_monitor.agent.collector.system import SystemCollector, primary_interface


def addr(family, address):
    return NS(family=family, address=address)


@pytest.fixture
def system(monkeypatch, diagnostics):
    hostname = Mock(return_value="test-host")
    monkeypatch.setattr("socket.gethostname", hostname)
    monkeypatch.setattr(
        "platform.freedesktop_os_release",
        lambda: {"NAME": "Test Linux", "VERSION_ID": "1"},
    )
    monkeypatch.setattr("platform.release", lambda: "test-kernel")
    monkeypatch.setattr("platform.machine", lambda: "test-arch")
    monkeypatch.setattr("psutil.boot_time", lambda: 123.0)
    state = NS(
        addresses={
            "test-link": [
                addr(socket.AF_INET, "192.0.2.10"),
                addr(socket.AF_INET6, "2001:db8::1"),
            ],
            "local": [addr(socket.AF_INET, "127.0.0.1")],
        },
        up=True,
        uptime="100.0 10.0",
    )
    monkeypatch.setattr("psutil.net_if_addrs", lambda: state.addresses)
    monkeypatch.setattr(
        "psutil.net_if_stats",
        lambda: {name: NS(isup=state.up) for name in state.addresses},
    )
    monkeypatch.setattr(
        Path,
        "read_text",
        lambda path, **kwargs: (
            state.uptime
            if str(path) == "/proc/uptime"
            else "Iface Destination Gateway Flags RefCnt Use Metric Mask\ntest-link 00000000 0 0001 0 0 1 0"
        ),
    )
    return SystemCollector(diagnostics), state, hostname


def test_static_cache_dynamic_refresh(system):
    collector, state, hostname = system
    first = collector.collect()
    assert (
        first.hostname,
        first.os_name,
        first.os_version,
        first.kernel_version,
        first.architecture,
    ) == ("test-host", "Test Linux", "1", "test-kernel", "test-arch")
    assert first.boot_time == 123 and first.uptime_seconds == 100
    assert first.primary_ip == "192.0.2.10"
    assert "127.0.0.1" in first.ip_addresses and "2001:db8::1" in first.ip_addresses
    state.addresses = {"new-link": [addr(socket.AF_INET, "198.51.100.20")]}
    state.uptime = "102.5 10"
    second = collector.collect()
    assert second.primary_ip == "198.51.100.20" and second.uptime_seconds == 102.5
    hostname.assert_called_once()


@pytest.mark.parametrize(
    "addresses",
    [
        {},
        {"local": [addr(socket.AF_INET, "127.0.0.1")]},
        {"v6": [addr(socket.AF_INET6, "::1")]},
    ],
)
def test_no_primary(system, addresses):
    collector, state, _ = system
    state.addresses = addresses
    assert collector.collect().primary_ip is None


def test_fallbacks(system, monkeypatch, diagnostics):
    collector, state, _ = system

    def fail():
        raise OSError("unavailable")

    monkeypatch.setattr("platform.freedesktop_os_release", fail)
    monkeypatch.setattr("psutil.boot_time", fail)
    monkeypatch.setattr("platform.system", lambda: "Linux")
    state.uptime = "invalid"
    result = collector.collect()
    assert result.os_name == "Linux" and result.os_version is None
    assert result.boot_time is None and result.uptime_seconds is None
    assert "system.os_release" in diagnostics.errors
    monkeypatch.setattr("psutil.boot_time", lambda: 900)
    state.uptime = "100 0"
    assert collector.collect().boot_time == 900


def test_uptime_wall_clock_and_route_error(system, monkeypatch, diagnostics):
    collector, state, _ = system
    state.uptime = "invalid"
    monkeypatch.setattr("time.time", lambda: 223)
    assert collector.collect().uptime_seconds == 100

    def fail(path, **kwargs):
        raise PermissionError("route blocked")

    monkeypatch.setattr(Path, "read_text", fail)
    assert (
        primary_interface(state.addresses, {"test-link": NS(isup=True)}, diagnostics)
        == "test-link"
    )
    assert "system.route" in diagnostics.errors


def test_default_route_metric(monkeypatch, diagnostics):
    addresses = {
        name: [addr(socket.AF_INET, ip)]
        for name, ip in [("link-a", "192.0.2.1"), ("link-b", "198.51.100.1")]
    }
    monkeypatch.setattr(
        Path,
        "read_text",
        lambda path: (
            "header\nlink-a 00000000 0 1 0 0 50 0\nlink-b 00000000 0 1 0 0 10 0\n"
        ),
    )
    assert (
        primary_interface(
            addresses, {name: NS(isup=True) for name in addresses}, diagnostics
        )
        == "link-b"
    )
