import json
from datetime import UTC, datetime

import pytest

from network_monitor.common.models import ProcessInfo, SystemMetricsSnapshot


@pytest.mark.parametrize("invalid", [float("nan"), float("inf"), -float("inf"), None])
def test_json_normalizes_nested_nonfinite(invalid):
    snapshot = SystemMetricsSnapshot(
        "test-id", "Máy chủ", datetime.now(UTC).isoformat()
    )
    snapshot.cpu.usage_percent = invalid
    snapshot.cpu.per_core_percent = [invalid]
    snapshot.processes.items = [ProcessInfo(1, cpu_percent=invalid)]
    snapshot.collection_errors = {"disk": "Không đọc được"}
    data = json.loads(
        snapshot.to_json(), parse_constant=lambda value: pytest.fail(value)
    )
    assert data["cpu"]["usage_percent"] is None
    assert data["cpu"]["per_core_percent"] == [None]
    assert data["processes"]["items"][0]["cpu_percent"] is None
    assert data["agent_name"] == "Máy chủ"
    assert data["schema_version"] == 1
    assert datetime.fromisoformat(data["timestamp"]).utcoffset().total_seconds() == 0
    assert set(data) == {
        "schema_version",
        "agent_id",
        "agent_name",
        "timestamp",
        "system",
        "cpu",
        "memory",
        "disk",
        "network",
        "processes",
        "collection_errors",
    }


def test_independent_models_and_dictionary():
    first = SystemMetricsSnapshot("one", "One", "2026-01-01T00:00:00+00:00")
    second = SystemMetricsSnapshot("two", "Two", first.timestamp)
    first.processes.items = []
    first.disk.devices = {}
    first.network.interfaces = []
    first.memory.ram.total_bytes = 1024
    data = first.to_dict()
    data["memory"]["ram"]["total_bytes"] = 0
    assert first.memory.ram.total_bytes == 1024
    assert second.memory.ram.total_bytes is None
    assert json.loads(first.to_json())["processes"]["items"] == []
