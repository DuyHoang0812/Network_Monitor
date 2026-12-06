import socket
from types import SimpleNamespace as NS

import psutil
import pytest

from network_monitor.agent.collector.network import NetworkCollector


def counter(sent=100, received=200):
    return NS(bytes_sent=sent, bytes_recv=received, packets_sent=3, packets_recv=4)


@pytest.fixture
def network(monkeypatch, diagnostics, clock):
    state = NS(
        counters={"uplink-test": counter(), "local-test": counter(500, 500)}, up=True
    )
    monkeypatch.setattr(
        "psutil.net_if_addrs",
        lambda: {
            "uplink-test": [
                NS(family=socket.AF_INET, address="192.0.2.2"),
                NS(family=socket.AF_INET6, address="2001:db8::2"),
            ],
            "local-test": [NS(family=socket.AF_INET, address="127.0.0.1")],
        },
    )
    monkeypatch.setattr(
        "psutil.net_if_stats",
        lambda: {
            name: NS(
                isup=state.up,
                mtu=1500,
                speed=0,
                flags="loopback" if name == "local-test" else "broadcast",
            )
            for name in state.counters or {}
        },
    )

    def counters(**kwargs):
        assert kwargs == {"pernic": True, "nowrap": False}
        return state.counters

    monkeypatch.setattr("psutil.net_io_counters", counters)
    monkeypatch.setattr(
        "network_monitor.agent.collector.network.primary_interface",
        lambda *args: "uplink-test",
    )
    return NetworkCollector(diagnostics), state


@pytest.mark.parametrize("elapsed", [1, 2.5, 0, -1])
def test_network_delta_and_metadata(network, clock, elapsed):
    collector, state = network
    first = collector.collect()
    assert first.totals.bytes_sent == 100 and first.totals.upload_speed_bps is None
    state.counters["uplink-test"] = counter(350, 700)
    clock.now += elapsed
    result = collector.collect()
    assert result.totals.upload_speed_bps == (250 / elapsed if elapsed > 0 else None)
    assert result.totals.download_speed_bps == (500 / elapsed if elapsed > 0 else None)
    item = next(item for item in result.interfaces if item.name == "uplink-test")
    assert item.ipv4_addresses == ["192.0.2.2"] and item.ipv6_addresses == [
        "2001:db8::2"
    ]
    assert item.is_up and item.mtu == 1500 and item.link_speed_mbps is None
    assert item.packets_sent == 3 and item.packets_received == 4
    assert result.primary_interface == "uplink-test"


def test_hotplug_reset_and_totals(network, clock):
    collector, state = network
    collector.collect()
    clock.now += 1
    state.counters["uplink-test"] = counter(1, 2)
    state.counters["bridge-test"] = counter()
    result = collector.collect()
    assert result.totals.upload_speed_bps is None
    assert (
        next(i for i in result.interfaces if i.name == "uplink-test").upload_speed_bps
        is None
    )
    state.counters = {"local-test": counter(1000, 1000)}
    clock.now += 1
    assert collector.collect().totals.bytes_sent == 0
    assert set(collector._previous) == {"local-test"}
    state.counters = None
    assert collector.collect().totals.bytes_sent is None
    assert collector._previous == {}


def test_all_providers_fail(monkeypatch, diagnostics):
    def fail(*args, **kwargs):
        raise OSError("unavailable")

    for name in ("net_if_addrs", "net_if_stats", "net_io_counters"):
        monkeypatch.setattr(f"psutil.{name}", fail)
    result = NetworkCollector(diagnostics).collect()
    assert result.interfaces is None and result.totals.bytes_sent is None
    assert len(diagnostics.errors) == 3


def test_unknown_loopback_classification(monkeypatch, diagnostics):
    monkeypatch.setattr("psutil.net_if_addrs", dict)
    monkeypatch.setattr("psutil.net_if_stats", dict)
    monkeypatch.setattr(
        "psutil.net_io_counters", lambda **kwargs: {"unknown": counter()}
    )
    result = NetworkCollector(diagnostics).collect()
    assert result.totals.bytes_sent is None
    assert "network.loopback" in diagnostics.errors


def test_link_down_mac_and_virtual_interface_totals(monkeypatch, diagnostics, clock):
    monkeypatch.setattr(
        "psutil.net_if_addrs",
        lambda: {
            "bridge-test": [
                NS(family=socket.AF_INET, address="192.0.2.1"),
                NS(family=psutil.AF_LINK, address="02:00:00:00:00:01"),
            ]
        },
    )
    state = NS(up=True)
    monkeypatch.setattr(
        "psutil.net_if_stats",
        lambda: {
            name: NS(isup=state.up, mtu=1400, speed=100, flags="broadcast")
            for name in ["bridge-test", "veth-test", "tunnel-test"]
        },
    )
    monkeypatch.setattr(
        "psutil.net_io_counters",
        lambda **kwargs: {
            name: counter() for name in ["bridge-test", "veth-test", "tunnel-test"]
        },
    )
    collector = NetworkCollector(diagnostics)
    first = collector.collect()
    assert first.totals.bytes_sent == 300
    assert first.interfaces[0].mac_address == "02:00:00:00:00:01"
    assert first.interfaces[0].link_speed_mbps == 100
    state.up = False
    clock.now += 1
    second = collector.collect()
    assert all(not item.is_up for item in second.interfaces)
    assert second.primary_interface is None
