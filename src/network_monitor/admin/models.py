"""Immutable application views. Snapshot mappings retain every schema-v1 field."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any


class AgentStatus(StrEnum):
    ONLINE = "ONLINE"
    OFFLINE = "OFFLINE"


@dataclass(frozen=True)
class AgentRecord:
    agent_id: str
    configured_name: str
    metadata: Mapping[str, Any]
    reported_name: str | None = None
    hostname: str | None = None
    status: AgentStatus = AgentStatus.OFFLINE
    session_id: str | None = None
    connected_at: datetime | None = None
    disconnected_at: datetime | None = None
    last_heartbeat_at: datetime | None = None
    last_seen_at: datetime | None = None
    disconnect_reason: str | None = None
    registrations: int = 0
    snapshots_received: int = 0
    revision: int = 0

    @property
    def display_name(self) -> str:
        return self.configured_name


@dataclass(frozen=True)
class StoredSnapshot:
    agent_id: str
    session_id: str
    snapshot_timestamp: str
    received_at: datetime
    received_monotonic: float
    snapshot: Mapping[str, Any]


@dataclass(frozen=True)
class HistorySample:
    agent_id: str
    session_id: str
    snapshot_timestamp: str
    received_at: datetime
    received_monotonic: float
    cpu_percent: float | None
    per_core_percent: tuple[float, ...] | None
    ram_percent: float | None
    swap_percent: float | None
    disk_read_bps: float | None
    disk_write_bps: float | None
    network_receive_bps: float | None
    network_transmit_bps: float | None
    load_average_1m: float | None
    load_average_5m: float | None
    load_average_15m: float | None

    @classmethod
    def from_snapshot(cls, stored: StoredSnapshot) -> "HistorySample":
        p = stored.snapshot
        cpu, memory, io, net = (
            p["cpu"],
            p["memory"],
            p["disk"]["io"],
            p["network"]["totals"],
        )
        return cls(
            stored.agent_id,
            stored.session_id,
            stored.snapshot_timestamp,
            stored.received_at,
            stored.received_monotonic,
            cpu["usage_percent"],
            cpu["per_core_percent"],
            memory["ram"]["usage_percent"],
            memory["swap"]["usage_percent"],
            io["read_speed_bps"],
            io["write_speed_bps"],
            net["download_speed_bps"],
            net["upload_speed_bps"],
            cpu["load_average_1m"],
            cpu["load_average_5m"],
            cpu["load_average_15m"],
        )


@dataclass(frozen=True)
class AgentOverview:
    agent: AgentRecord
    metrics_available: bool
    stale: bool
    metrics_age: float | None
    last_metrics_received_at: datetime | None
    latest_snapshot_timestamp: str | None
    history_samples: int
    cpu_percent: float | None = None
    ram_percent: float | None = None
    disk_partitions: tuple[Mapping[str, Any], ...] | None = None
    network_receive_bps: float | None = None
    network_transmit_bps: float | None = None
    uptime_seconds: float | None = None
    process_count: int | None = None


@dataclass(frozen=True)
class AgentDetail:
    overview: AgentOverview
    latest: StoredSnapshot | None
    history: tuple[HistorySample, ...]


@dataclass(frozen=True)
class GlobalSummary:
    total_agents: int
    online_agents: int
    offline_agents: int
    agents_with_metrics: int
    agents_without_metrics: int
    agents_with_stale_metrics: int


@dataclass(frozen=True)
class Overview:
    revision: int
    observed_monotonic: float
    agents: tuple[AgentOverview, ...]
    summary: GlobalSummary
