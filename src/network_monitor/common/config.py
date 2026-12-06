"""Agent TOML configuration and logging, without networking side effects."""

import logging
import math
import tomllib
from dataclasses import dataclass
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any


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
    with path.open("rb") as stream:
        data = tomllib.load(stream)
    hosts = data.get("hosts")
    if not isinstance(hosts, list):
        raise TypeError("hosts must be an array of tables")
    result = set()
    for host in hosts:
        identity = _text(host, "id")
        if type(host.get("enabled", True)) is not bool or identity in result:
            raise ValueError("Invalid or duplicate host")
        if host.get("enabled", True):
            result.add(identity)
    return result


def load_admin_logging(path: Path):
    with path.open("rb") as stream:
        data = tomllib.load(stream)
    settings = data.get("logging", {})
    level = settings.get("level", "INFO")
    if level not in ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"):
        raise ValueError("Invalid logging level")
    file = settings.get("file")
    return AgentConfig("admin", "Admin", 1, level, Path(file) if file else None)
