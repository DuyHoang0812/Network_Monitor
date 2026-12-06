"""Per-interface byte rates. All *_bps fields mean bytes/second, never bits."""

import socket
import time
from typing import Any

import psutil

from network_monitor.common.models import (
    NetworkInterfaceMetrics,
    NetworkMetrics,
    NetworkTotals,
)

from ._support import Diagnostics, rate
from .system import is_loopback, primary_interface


class NetworkCollector:
    def __init__(self, diagnostics: Diagnostics) -> None:
        self.diagnostics = diagnostics
        self._previous: dict[str, tuple[float, Any]] = {}
        self._members: set[str] | None = None

    def collect(self) -> NetworkMetrics:
        d = self.diagnostics
        addresses = d.attempt("network.addresses", psutil.net_if_addrs, None)
        stats = d.attempt("network.stats", psutil.net_if_stats, None)
        counters = d.attempt(
            "network.io",
            lambda: psutil.net_io_counters(pernic=True, nowrap=False),
            None,
        )
        now = time.monotonic()
        if addresses is None and stats is None and counters is None:
            self._previous = {}
            self._members = None
            return NetworkMetrics()
        names = set(addresses or {}) | set(stats or {}) | set(counters or {})
        interfaces = []
        loopbacks: set[str] = set()
        unknown: set[str] = set()
        for name in sorted(names):
            item = NetworkInterfaceMetrics(name)
            entries = (addresses or {}).get(name)
            info = (stats or {}).get(name)
            if entries is not None:
                item.ipv4_addresses = [
                    a.address for a in entries if a.family == socket.AF_INET
                ]
                item.ipv6_addresses = [
                    a.address for a in entries if a.family == socket.AF_INET6
                ]
                item.mac_address = next(
                    (a.address for a in entries if a.family == psutil.AF_LINK),
                    None,
                )
            flags = getattr(info, "flags", "") if info else ""
            ips = (item.ipv4_addresses or []) + (item.ipv6_addresses or [])
            if "loopback" in flags.split(",") or any(is_loopback(ip) for ip in ips):
                loopbacks.add(name)
            elif not flags and not ips:
                unknown.add(name)
            if info is not None:
                item.is_up, item.mtu = info.isup, info.mtu
                item.link_speed_mbps = info.speed if info.speed > 0 else None
            current = (counters or {}).get(name)
            if current is not None:
                old = self._previous.get(name)
                elapsed = now - old[0] if old else 0.0
                item.bytes_sent, item.bytes_received = (
                    current.bytes_sent,
                    current.bytes_recv,
                )
                item.packets_sent = current.packets_sent
                item.packets_received = current.packets_recv
                item.upload_speed_bps = rate(
                    current.bytes_sent,
                    old[1].bytes_sent if old else None,
                    elapsed,
                )
                item.download_speed_bps = rate(
                    current.bytes_recv,
                    old[1].bytes_recv if old else None,
                    elapsed,
                )
            interfaces.append(item)
        result = NetworkMetrics(interfaces=interfaces)
        if addresses is not None and stats is not None:
            result.primary_interface = primary_interface(addresses, stats, d)
        members = set(counters or {}) - loopbacks
        if counters is not None and not (members & unknown):
            selected = [item for item in interfaces if item.name in members]
            result.totals = NetworkTotals(
                bytes_sent=sum(item.bytes_sent for item in selected),
                bytes_received=sum(item.bytes_received for item in selected),
            )
            if members == self._members:
                for attr in ("upload_speed_bps", "download_speed_bps"):
                    values = [getattr(item, attr) for item in selected]
                    if all(value is not None for value in values):
                        setattr(result.totals, attr, sum(values))
        elif members & unknown:
            d.report(
                "network.loopback",
                "Unable to classify all interfaces; totals unavailable",
            )
        self._members = members if counters is not None else None
        self._previous = {
            name: (now, value) for name, value in (counters or {}).items()
        }
        return result
