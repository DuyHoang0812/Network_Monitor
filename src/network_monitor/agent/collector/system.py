"""Cached OS identity and live interface/uptime information; no Internet probes."""

import ipaddress
import platform
import socket
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

import psutil

from network_monitor.common.models import SystemInfo

from ._support import Diagnostics


def is_loopback(address: str) -> bool:
    return ipaddress.ip_address(address.split("%")[0]).is_loopback


def primary_interface(
    addresses: dict[str, list[Any]],
    stats: dict[str, Any],
    diagnostics: Diagnostics,
) -> str | None:
    candidates = [
        name
        for name, entries in addresses.items()
        if name in stats
        and stats[name].isup
        and any(
            a.family == socket.AF_INET and not is_loopback(a.address) for a in entries
        )
    ]
    # Reading the kernel route table requires neither DNS nor an outgoing connection.
    try:
        routes = []
        for line in Path("/proc/net/route").read_text().splitlines()[1:]:
            fields = line.split()
            if (
                len(fields) >= 8
                and fields[1] == "00000000"
                and int(fields[3], 16) & 1
                and fields[0] in candidates
            ):
                routes.append((int(fields[6]), fields[0]))
        if routes:
            return min(routes)[1]
    except (OSError, ValueError) as exc:
        diagnostics.report("system.route", str(exc))
    return min(candidates) if candidates else None


class SystemCollector:
    def __init__(self, diagnostics: Diagnostics) -> None:
        self.diagnostics = diagnostics
        self._static: SystemInfo | None = None

    def _identity(self) -> SystemInfo:
        release = self.diagnostics.attempt(
            "system.os_release", platform.freedesktop_os_release, {}
        )
        return SystemInfo(
            hostname=socket.gethostname(),
            os_name=release.get("NAME") or platform.system(),
            os_version=release.get("VERSION_ID") or release.get("VERSION") or None,
            kernel_version=platform.release(),
            architecture=platform.machine(),
            boot_time=self.diagnostics.attempt(
                "system.boot_time", psutil.boot_time, None
            ),
        )

    def collect(self) -> SystemInfo:
        if self._static is None:
            self._static = self._identity()
        elif self._static.boot_time is None:
            self._static.boot_time = self.diagnostics.attempt(
                "system.boot_time",
                psutil.boot_time,
                None,
            )
        result = replace(self._static)
        addresses = self.diagnostics.attempt(
            "system.addresses", psutil.net_if_addrs, None
        )
        stats = self.diagnostics.attempt("system.interfaces", psutil.net_if_stats, {})
        if addresses is not None:
            result.ip_addresses = sorted(
                {
                    a.address
                    for entries in addresses.values()
                    for a in entries
                    if a.family in (socket.AF_INET, socket.AF_INET6)
                }
            )
            name = primary_interface(addresses, stats, self.diagnostics)
            if name:
                result.primary_ip = next(
                    a.address
                    for a in addresses[name]
                    if a.family == socket.AF_INET and not is_loopback(a.address)
                )
        # /proc/uptime is independent of wall-clock adjustments and includes suspend.
        try:
            result.uptime_seconds = float(Path("/proc/uptime").read_text().split()[0])
        except (OSError, ValueError, IndexError) as exc:
            self.diagnostics.report("system.uptime", str(exc))
            if result.boot_time is not None:
                result.uptime_seconds = max(0.0, time.time() - result.boot_time)
        return result
