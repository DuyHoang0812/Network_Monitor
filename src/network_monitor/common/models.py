"""Schema v1: bytes, bytes/second, MHz, Unix seconds and UTC ISO timestamps."""

import json
import math
from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class SystemInfo:
    hostname: str | None = None
    os_name: str | None = None
    os_version: str | None = None
    kernel_version: str | None = None
    architecture: str | None = None
    ip_addresses: list[str] | None = None
    primary_ip: str | None = None
    boot_time: float | None = None
    uptime_seconds: float | None = None


@dataclass
class CPUMetrics:
    usage_percent: float | None = None
    per_core_percent: list[float] | None = None
    physical_cores: int | None = None
    logical_cores: int | None = None
    frequency_current_mhz: float | None = None
    frequency_min_mhz: float | None = None
    frequency_max_mhz: float | None = None
    load_average_1m: float | None = None
    load_average_5m: float | None = None
    load_average_15m: float | None = None


@dataclass
class RAMMetrics:
    total_bytes: int | None = None
    used_bytes: int | None = None
    available_bytes: int | None = None
    free_bytes: int | None = None
    cached_bytes: int | None = None
    buffers_bytes: int | None = None
    usage_percent: float | None = None


@dataclass
class SwapMetrics:
    total_bytes: int | None = None
    used_bytes: int | None = None
    free_bytes: int | None = None
    usage_percent: float | None = None


@dataclass
class MemoryMetrics:
    ram: RAMMetrics = field(default_factory=RAMMetrics)
    swap: SwapMetrics = field(default_factory=SwapMetrics)


@dataclass
class DiskPartitionMetrics:
    device: str
    mount_point: str
    filesystem_type: str
    total_bytes: int | None = None
    used_bytes: int | None = None
    free_bytes: int | None = None
    usage_percent: float | None = None


@dataclass
class DiskIOMetrics:
    read_bytes: int | None = None
    write_bytes: int | None = None
    read_count: int | None = None
    write_count: int | None = None
    read_speed_bps: float | None = None
    write_speed_bps: float | None = None


@dataclass
class DiskMetrics:
    partitions: list[DiskPartitionMetrics] | None = None
    io: DiskIOMetrics = field(default_factory=DiskIOMetrics)
    devices: dict[str, DiskIOMetrics] | None = None


@dataclass
class NetworkInterfaceMetrics:
    name: str
    ipv4_addresses: list[str] | None = None
    ipv6_addresses: list[str] | None = None
    mac_address: str | None = None
    is_up: bool | None = None
    mtu: int | None = None
    link_speed_mbps: int | None = None
    bytes_sent: int | None = None
    bytes_received: int | None = None
    packets_sent: int | None = None
    packets_received: int | None = None
    upload_speed_bps: float | None = None
    download_speed_bps: float | None = None


@dataclass
class NetworkTotals:
    bytes_sent: int | None = None
    bytes_received: int | None = None
    upload_speed_bps: float | None = None
    download_speed_bps: float | None = None


@dataclass
class NetworkMetrics:
    interfaces: list[NetworkInterfaceMetrics] | None = None
    totals: NetworkTotals = field(default_factory=NetworkTotals)
    primary_interface: str | None = None


@dataclass
class ProcessInfo:
    pid: int
    ppid: int | None = None
    name: str | None = None
    username: str | None = None
    status: str | None = None
    cpu_percent: float | None = None
    memory_percent: float | None = None
    memory_rss_bytes: int | None = None
    memory_vms_bytes: int | None = None
    num_threads: int | None = None
    create_time: float | None = None


@dataclass
class ProcessMetrics:
    total_processes: int | None = None
    running_processes: int | None = None
    sleeping_processes: int | None = None
    stopped_processes: int | None = None
    zombie_processes: int | None = None
    other_processes: int | None = None
    items: list[ProcessInfo] | None = None
    top_cpu: list[ProcessInfo] | None = None
    top_memory: list[ProcessInfo] | None = None


def _finite_values(value: Any) -> Any:
    """Normalize unsupported floating values to JSON null, including nested fields."""
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {key: _finite_values(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_finite_values(item) for item in value]
    return value


@dataclass
class SystemMetricsSnapshot:
    agent_id: str
    agent_name: str
    timestamp: str
    schema_version: int = field(default=1, init=False)
    system: SystemInfo = field(default_factory=SystemInfo)
    cpu: CPUMetrics = field(default_factory=CPUMetrics)
    memory: MemoryMetrics = field(default_factory=MemoryMetrics)
    disk: DiskMetrics = field(default_factory=DiskMetrics)
    network: NetworkMetrics = field(default_factory=NetworkMetrics)
    processes: ProcessMetrics = field(default_factory=ProcessMetrics)
    collection_errors: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return _finite_values(asdict(self))

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=True, allow_nan=False)
