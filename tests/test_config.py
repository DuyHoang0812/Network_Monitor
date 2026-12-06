import logging
from dataclasses import replace
from pathlib import Path

import pytest

from network_monitor.common.config import configure_logging, load_agent_config

VALID = '[agent]\nid="test-id"\nname="Test Agent"\n[collector]\ninterval=1.0\n'


def write_config(tmp_path, text):
    path = tmp_path / "agent.toml"
    path.write_text(text)
    return path


def test_repository_config():
    config = load_agent_config(Path("config/agent.toml"))
    assert config.agent_id == "server-01"
    assert config.agent_name == "Ubuntu Server 01"
    assert config.interval == 1.0


@pytest.mark.parametrize("value", ["0", "-1", "nan", "inf", "-inf", '"fast"', "true"])
def test_invalid_intervals(tmp_path, value):
    with pytest.raises(ValueError, match="interval"):
        load_agent_config(write_config(tmp_path, VALID.replace("1.0", value)))


@pytest.mark.parametrize("key", ["id", "name"])
@pytest.mark.parametrize("replacement", [None, '""', '"   "', "123"])
def test_required_identity(tmp_path, key, replacement):
    lines = VALID.splitlines()
    lines = [line for line in lines if not line.startswith(f"{key}=")]
    if replacement is not None:
        lines.insert(1, f"{key}={replacement}")
    with pytest.raises(ValueError):
        load_agent_config(write_config(tmp_path, "\n".join(lines)))


def test_missing_interval_is_configuration_error(tmp_path):
    with pytest.raises(ValueError, match="interval"):
        load_agent_config(write_config(tmp_path, VALID.replace("interval=1.0", "")))


@pytest.mark.parametrize(
    "text",
    [
        "[",
        "",
        '[agent]\nid="x"',
        VALID + '[logging]\nlevel="BAD"',
        VALID + "[logging]\nfile=123",
        VALID + '[logging]\nfile=""',
    ],
)
def test_invalid_file_contents(tmp_path, text):
    with pytest.raises((ValueError, TypeError)):
        load_agent_config(write_config(tmp_path, text))


def test_missing_file(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_agent_config(tmp_path / "missing.toml")


def test_logging_directory_handlers_and_rotation(tmp_path, capsys):
    config = load_agent_config(write_config(tmp_path, VALID))
    config = replace(config, log_level="DEBUG", log_file=tmp_path / "new" / "agent.log")
    logger = logging.getLogger("network_monitor")
    old_handlers, old_level, old_propagate = (
        logger.handlers[:],
        logger.level,
        logger.propagate,
    )
    logger.handlers = []
    try:
        configure_logging(config)
        configure_logging(config)
        assert len(logger.handlers) == 2
        logger.debug("diagnostic-message")
        logger.info("single-message")
        logger.error("error-message")
        text = config.log_file.read_text()
        assert text.count("single-message") == 1
        assert "diagnostic-message" in text and "error-message" in text
        assert capsys.readouterr().out == ""
        file_handler = logger.handlers[1]
        assert file_handler.maxBytes > 0 and file_handler.backupCount == 3
        with pytest.raises(OSError):
            configure_logging(replace(config, log_file=tmp_path))
    finally:
        for handler in logger.handlers:
            handler.close()
        logger.handlers = old_handlers
        logger.setLevel(old_level)
        logger.propagate = old_propagate


def test_invalid_logging_table(tmp_path):
    with pytest.raises(TypeError, match="logging"):
        load_agent_config(write_config(tmp_path, "logging = 123\n" + VALID))
