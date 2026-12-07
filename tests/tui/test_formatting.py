import pytest

from network_monitor.tui.formatting import (
    disk_usage,
    metrics_age,
    network_speed,
    percentage,
    uptime,
)


@pytest.mark.parametrize(
    "value,expected", [(None, "N/A"), (0, "0.0%"), (12.44, "12.4%")]
)
def test_percentage(value, expected):
    assert percentage(value) == expected


@pytest.mark.parametrize(
    "value,expected",
    [
        (None, "N/A"),
        (0, "0 B/s"),
        (512, "512 B/s"),
        (1024, "1.0 KiB/s"),
        (1258291, "1.2 MiB/s"),
        (2576980377, "2.4 GiB/s"),
    ],
)
def test_speed(value, expected):
    assert network_speed(value) == expected


@pytest.mark.parametrize(
    "value,expected",
    [
        (None, "N/A"),
        (0, "0s"),
        (45, "45s"),
        (750, "12m 30s"),
        (15600, "4h 20m"),
        (187200, "2d 4h"),
    ],
)
def test_uptime(value, expected):
    assert uptime(value) == expected


@pytest.mark.parametrize(
    "value,expected",
    [(None, "N/A"), (0, "0.0s ago"), (12.5, "12.5s ago"), (120, "2m ago")],
)
def test_age(value, expected):
    assert metrics_age(value) == expected


def test_disk_root_only():
    assert disk_usage(None) == "N/A"
    assert disk_usage(({"mount_point": "/home", "usage_percent": 80},)) == "N/A"
    assert disk_usage(({"mount_point": "/", "usage_percent": 0},)) == "0.0%"
    assert disk_usage(({"mount_point": "/", "usage_percent": None},)) == "N/A"
