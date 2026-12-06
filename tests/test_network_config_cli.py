import signal
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

from network_monitor.admin import __main__ as admin
from network_monitor.agent import __main__ as agent
from network_monitor.common.config import (
    ConnectionConfig,
    load_admin_logging,
    load_connection_config,
    load_hosts,
)


@pytest.mark.parametrize(
    "key,value",
    [
        ("host", ""),
        ("port", 0),
        ("port", True),
        ("port", 65536),
        ("max_message_size", -1),
        ("heartbeat_interval", float("inf")),
        ("heartbeat_timeout", 2),
        ("connect_timeout", False),
        ("reconnect_interval", 0),
        ("io_timeout", float("nan")),
    ],
)
def test_config_invalid(key, value):
    with pytest.raises(ValueError):
        ConnectionConfig(**{key: value})


def test_config_loaders(tmp_path):
    assert (
        load_connection_config(Path("config/admin.toml"), admin=True).host == "0.0.0.0"
    )
    assert load_connection_config(Path("config/agent.toml")).heartbeat_timeout == 10
    assert load_hosts(Path("config/hosts.toml")) == {"server-01", "server-02"}
    assert load_admin_logging(Path("config/admin.toml")).log_file == Path(
        "logs/admin.log"
    )
    path = tmp_path / "config.toml"
    for text in (
        "",
        '[[hosts]]\nid="x"\nenabled="yes"',
        '[[hosts]]\nid="x"\n[[hosts]]\nid="x"',
    ):
        path.write_text(text)
        with pytest.raises((ValueError, TypeError)):
            load_hosts(path)
    path.write_text('[[hosts]]\nid="x"\nenabled=false')
    assert load_hosts(path) == set()
    path.write_text('[logging]\nlevel="BAD"')
    with pytest.raises(ValueError):
        load_admin_logging(path)


def test_admin_cli(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["admin"])
    server = Mock()
    monkeypatch.setattr(admin, "TCPServer", Mock(return_value=server))
    monkeypatch.setattr(admin, "configure_logging", lambda _: None)
    monkeypatch.setattr(
        admin.time,
        "sleep",
        lambda _: signal.getsignal(signal.SIGTERM)(signal.SIGTERM, None),
    )
    assert admin.main() == 0
    server.start.assert_called_once()
    server.stop.assert_called_once()
    monkeypatch.setattr(sys, "argv", ["admin", "--config", "/nonexistent"])
    assert admin.main() == 2


@pytest.mark.parametrize("flag", ["--once", "--json"])
def test_incompatible_flags(monkeypatch, flag):
    monkeypatch.setattr(sys, "argv", ["agent", "--connect", flag])
    with pytest.raises(SystemExit) as error:
        agent.main()
    assert error.value.code == 2


def test_network_cli_callback(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["agent", "--connect"])
    monkeypatch.setattr(agent, "configure_logging", lambda _: None)
    client = Mock()
    client.start.return_value = client
    monkeypatch.setattr(agent, "TCPClient", Mock(return_value=client))
    collector = Mock()

    def run(callback, stop):
        assert callback == client.submit
        signal.getsignal(signal.SIGTERM)(signal.SIGTERM, None)
        assert stop.is_set()

    collector.run.side_effect = run
    monkeypatch.setattr(agent, "SystemMetricsCollector", Mock(return_value=collector))
    assert agent.main() == 0
    client.stop.assert_called_once()
