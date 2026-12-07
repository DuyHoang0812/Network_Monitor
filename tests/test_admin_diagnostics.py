import logging
import signal
import sys
from unittest.mock import Mock

import pytest

from network_monitor.admin import __main__ as admin
from network_monitor.admin.diagnostics import configure_diagnostic_logging


@pytest.mark.parametrize("sig", [signal.SIGINT, signal.SIGTERM])
def test_status_cli_and_signal_restoration(monkeypatch, capsys, sig):
    monkeypatch.setattr(sys, "argv", ["admin", "--status", "--refresh-interval", "0.1"])
    server = Mock()
    monkeypatch.setattr(admin, "TCPServer", Mock(return_value=server))
    monkeypatch.setattr(admin, "configure_logging", lambda _: None)
    monkeypatch.setattr(admin, "configure_diagnostic_logging", lambda: None)
    previous = signal.getsignal(sig)
    monkeypatch.setattr(admin.time, "sleep", lambda _: signal.getsignal(sig)(sig, None))
    assert admin.main() == 0
    assert signal.getsignal(sig) == previous
    output = capsys.readouterr().out
    assert "server-01" in output and "server-02" in output
    assert "Offline: 2" in output and "NOT AVAILABLE" in output
    server.start.assert_called_once()
    server.stop.assert_called_once()


@pytest.mark.parametrize("value", ["0", "-1", "nan", "inf"])
def test_invalid_refresh_interval(monkeypatch, value):
    monkeypatch.setattr(sys, "argv", ["admin", "--refresh-interval", value])
    with pytest.raises(SystemExit) as exc:
        admin.main()
    assert exc.value.code == 2


def test_invalid_monitor_config_does_not_start_server(monkeypatch, tmp_path, capsys):
    config = tmp_path / "admin.toml"
    config.write_text("[monitor]\nhistory_size=0")
    monkeypatch.setattr(sys, "argv", ["admin", "--config", str(config)])
    monkeypatch.setattr(admin, "configure_logging", lambda _: None)
    server = Mock()
    monkeypatch.setattr(admin, "TCPServer", server)
    assert admin.main() == 2
    assert "history_size" in capsys.readouterr().err
    server.assert_not_called()


def test_diagnostic_logging_keeps_file_logs(tmp_path):
    logger = logging.getLogger("network_monitor")
    old = logger.handlers
    console = logging.StreamHandler()
    file = logging.FileHandler(tmp_path / "admin.log")
    logger.handlers = [console, file]
    try:
        configure_diagnostic_logging()
        assert console.level > logging.CRITICAL
        assert file.level == logging.NOTSET
    finally:
        console.close()
        file.close()
        logger.handlers = old
