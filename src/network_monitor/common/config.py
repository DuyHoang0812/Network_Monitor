"""Agent TOML configuration and logging, without networking side effects."""

import logging
import math
import tomllib
from dataclasses import dataclass
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from network_monitor.common.events import freeze


@dataclass(frozen=True)
class AgentConfig:
    agent_id: str
    agent_name: str
    interval: float
    log_level: str
    log_file: Path | None


def _table(data: dict[str, Any], name: str) -> dict[str, Any]:
    value = data.get(name)
    if not isinstance(value, dict):
        raise TypeError(f"Missing or invalid [{name}] section")
    return value


def _text(data: dict[str, Any], key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{key} must be a non-empty string")
    return value.strip()


def load_agent_config(path: Path) -> AgentConfig:
    with path.open("rb") as stream:
        data = tomllib.load(stream)
    agent = _table(data, "agent")
    collector = _table(data, "collector")
    interval = collector.get("interval")
    if (
        isinstance(interval, bool)
        or not isinstance(interval, (int, float))
        or not math.isfinite(interval)
        or interval <= 0
    ):
        raise ValueError("[collector].interval must be finite and greater than zero")
    settings = data.get("logging", {})
    if not isinstance(settings, dict):
        raise TypeError("[logging] must be a table")
    level = settings.get("level", "INFO")
    if not isinstance(level, str) or level.upper() not in {
        "DEBUG",
        "INFO",
        "WARNING",
        "ERROR",
        "CRITICAL",
    }:
        raise ValueError("Invalid [logging].level")
    file = settings.get("file")
    if file is not None and (not isinstance(file, str) or not file.strip()):
        raise ValueError("[logging].file must be a non-empty path")
    # Relative log paths follow the working directory, matching Phase 01 config.
    return AgentConfig(
        _text(agent, "id"),
        _text(agent, "name"),
        float(interval),
        level.upper(),
        Path(file).expanduser() if file is not None else None,
    )


def configure_logging(config: AgentConfig) -> None:
    logger = logging.getLogger("network_monitor")
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    if config.log_file is not None:
        config.log_file.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(
            RotatingFileHandler(
                config.log_file,
                maxBytes=5 * 1024 * 1024,
                backupCount=3,
                encoding="utf-8",
            )
        )
    formatter = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    for handler in logger.handlers[:]:
        logger.removeHandler(handler)
        handler.close()
    for handler in handlers:
        handler.setFormatter(formatter)
        logger.addHandler(handler)
    logger.setLevel(config.log_level)
    logger.propagate = False


@dataclass(frozen=True)
class ConnectionConfig:
    host: str = "127.0.0.1"
    port: int = 9000
    heartbeat_interval: float = 3.0
    heartbeat_timeout: float = 10.0
    reconnect_interval: float = 5.0
    connect_timeout: float = 5.0
    registration_timeout: float = 5.0
    io_timeout: float = 1.0
    max_message_size: int = 16 * 1024 * 1024
    max_connections: int = 32
    backlog: int = 32

    def __post_init__(self):
        if not isinstance(self.host, str) or not self.host.strip():
            raise ValueError("host must not be empty")
        for key in ("port", "max_message_size", "max_connections", "backlog"):
            value = getattr(self, key)
            limit = 65535 if key == "port" else 2**32 - 1
            if type(value) is not int or not 0 < value <= limit:
                raise ValueError(f"Invalid {key}")
        for key in (
            "heartbeat_interval",
            "heartbeat_timeout",
            "reconnect_interval",
            "connect_timeout",
            "registration_timeout",
            "io_timeout",
        ):
            value = getattr(self, key)
            if (
                type(value) not in (int, float)
                or not math.isfinite(value)
                or value <= 0
            ):
                raise ValueError(f"Invalid {key}")
        if self.heartbeat_timeout <= self.heartbeat_interval:
            raise ValueError("heartbeat_timeout must exceed heartbeat_interval")


def load_connection_config(path: Path, *, admin=False):
    with path.open("rb") as stream:
        data = tomllib.load(stream)
    server = _table(data, "server")
    options = _table(data, "monitor" if admin else "connection")
    keys = ConnectionConfig.__dataclass_fields__
    values = {k: v for k, v in server.items() if k in keys}
    values.update({k: v for k, v in options.items() if k in keys})
    if admin:
        values["heartbeat_interval"] = min(
            3.0, values.get("heartbeat_timeout", 10.0) / 2
        )
    return ConnectionConfig(**values)


def load_hosts(path: Path):
    """Compatibility API: enabled IDs, as in Phase 03."""
    return {host.agent_id for host in load_host_configs(path) if host.enabled}


@dataclass(frozen=True)
class HostConfig:
    agent_id: str
    name: str
    enabled: bool = True
    metadata: Any = None

    def __post_init__(self):
        if not isinstance(self.agent_id, str) or not self.agent_id.strip():
            raise ValueError("Invalid host ID")
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("Invalid host name")
        if type(self.enabled) is not bool:
            raise ValueError("Invalid host enabled flag")
        object.__setattr__(self, "metadata", freeze(self.metadata or {}))


def load_host_configs(path: Path) -> tuple[HostConfig, ...]:
    """Preserve configuration order and metadata, including disabled hosts."""
    with path.open("rb") as stream:
        data = tomllib.load(stream)
    hosts = data.get("hosts")
    if not isinstance(hosts, list):
        raise TypeError("hosts must be an array of tables")
    result = []
    seen = set()
    for host in hosts:
        if not isinstance(host, dict):
            raise TypeError("Each host must be a table")
        identity = _text(host, "id")
        if type(host.get("enabled", True)) is not bool or identity in seen:
            raise ValueError("Invalid or duplicate host")
        seen.add(identity)
        result.append(
            HostConfig(
                identity,
                _text(host, "name") if "name" in host else identity,
                host.get("enabled", True),
                {k: v for k, v in host.items() if k not in {"id", "name", "enabled"}},
            )
        )
    return tuple(result)


@dataclass(frozen=True)
class MonitorConfig:
    history_size: int = 120
    metrics_stale_after: float = 5.0

    def __post_init__(self):
        if type(self.history_size) is not int or self.history_size <= 0:
            raise ValueError("history_size must be a positive integer")
        if (
            type(self.metrics_stale_after) not in (int, float)
            or not math.isfinite(self.metrics_stale_after)
            or self.metrics_stale_after <= 0
        ):
            raise ValueError("metrics_stale_after must be finite and positive")


def load_monitor_config(path: Path) -> MonitorConfig:
    with path.open("rb") as stream:
        monitor = _table(tomllib.load(stream), "monitor")
    return MonitorConfig(
        **{
            key: monitor[key]
            for key in MonitorConfig.__dataclass_fields__
            if key in monitor
        }
    )


def load_admin_logging(path: Path):
    with path.open("rb") as stream:
        data = tomllib.load(stream)
    settings = data.get("logging", {})
    if not isinstance(settings, dict):
        raise TypeError("[logging] must be a table")
    level = settings.get("level", "INFO")
    if level not in ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"):
        raise ValueError("Invalid logging level")
    file = settings.get("file")
    if file is not None and (not isinstance(file, str) or not file.strip()):
        raise ValueError("[logging].file must be a non-empty path")
    return AgentConfig("admin", "Admin", 1, level, Path(file) if file else None)
