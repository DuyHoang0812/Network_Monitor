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
