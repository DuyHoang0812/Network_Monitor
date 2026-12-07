"""Presentation-only formatting; rates and ages already come from the provider."""

import math


def finite(value):
    return isinstance(value, (int, float)) and math.isfinite(value)


def percentage(value):
    return f"{value:.1f}%" if finite(value) else "N/A"


def network_speed(value):
    if not finite(value):
        return "N/A"
    for unit in ("B/s", "KiB/s", "MiB/s", "GiB/s", "TiB/s"):
        if value < 1024 or unit == "TiB/s":
            return f"{value:.0f} {unit}" if unit == "B/s" else f"{value:.1f} {unit}"
        value /= 1024


def uptime(value):
    if not finite(value):
        return "N/A"
    seconds = max(0, int(value))
    days, hours = divmod(seconds // 3600, 24)
    minutes, seconds = divmod(seconds % 3600, 60)
    if days:
        return f"{days}d {hours}h"
    if hours:
        return f"{hours}h {minutes}m"
    if minutes:
        return f"{minutes}m {seconds}s"
    return f"{seconds}s"


def metrics_age(value):
    if not finite(value):
        return "N/A"
    return f"{value:.1f}s ago" if value < 60 else f"{int(value // 60)}m ago"


def disk_usage(partitions):
    for partition in partitions or ():
        if partition.get("mount_point") == "/":
            return percentage(partition.get("usage_percent"))
    return "N/A"


def freshness(row):
    return (
        "NOT AVAILABLE"
        if not row.metrics_available
        else "STALE"
        if row.stale
        else "FRESH"
    )


def safe(value):
    return (
        "N/A"
        if value is None
        else "".join(c if c.isprintable() else "?" for c in str(value))
    )


def storage(value):
    if not finite(value):
        return "N/A"
    for unit in ("B", "KiB", "MiB", "GiB", "TiB", "PiB"):
        if abs(value) < 1024 or unit == "PiB":
            return f"{value:.0f} B" if unit == "B" else f"{value:.2f} {unit}"
        value /= 1024


def bit_rate(value):
    if not finite(value):
        return "N/A"
    value *= 8
    for unit in ("bit/s", "Kibit/s", "Mibit/s", "Gibit/s", "Tibit/s"):
        if abs(value) < 1024 or unit == "Tibit/s":
            return f"{value:.1f} {unit}"
        value /= 1024


def frequency(value):
    return f"{value / 1000:.2f} GHz" if finite(value) else "N/A"


def load_average(cpu):
    return " / ".join(
        f"{value:.2f}" if finite(value := cpu.get(f"load_average_{period}m")) else "N/A"
        for period in (1, 5, 15)
    )


def capacity_percent(value, total):
    """Display a capacity fraction, never redefine Collector usage semantics."""
    return (
        value / total * 100 if finite(value) and finite(total) and total > 0 else None
    )
