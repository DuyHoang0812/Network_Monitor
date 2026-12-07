"""Presentation-only formatting; rates and ages already come from the provider."""


def percentage(value):
    return "N/A" if value is None else f"{value:.1f}%"


def network_speed(value):
    if value is None:
        return "N/A"
    for unit in ("B/s", "KiB/s", "MiB/s", "GiB/s", "TiB/s"):
        if value < 1024 or unit == "TiB/s":
            return f"{value:.0f} {unit}" if unit == "B/s" else f"{value:.1f} {unit}"
        value /= 1024


def uptime(value):
    if value is None:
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
    if value is None:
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
