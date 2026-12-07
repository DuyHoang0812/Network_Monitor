import signal
import sys
from unittest.mock import Mock

import pytest

from network_monitor.admin import __main__ as admin


@pytest.mark.parametrize(
    "failure", [None, OSError("bind failed"), RuntimeError("UI failed")]
)
def test_cli_lifecycle(monkeypatch, capsys, failure):
    monkeypatch.setattr(sys, "argv", ["admin", "--tui", "--refresh-interval", "2"])
    server, app = Mock(), Mock()
    server_factory = Mock(return_value=server)
    app_factory = Mock(return_value=app)
    if isinstance(failure, OSError):
        server.start.side_effect = failure
    elif failure:
        app.run.side_effect = failure
    monkeypatch.setattr(admin, "TCPServer", server_factory)
    monkeypatch.setattr("network_monitor.tui.app.NetworkMonitorApp", app_factory)
    monkeypatch.setattr(admin, "configure_logging", Mock())
    quiet = Mock()
    monkeypatch.setattr(admin, "configure_diagnostic_logging", quiet)
    previous = {sig: signal.getsignal(sig) for sig in (signal.SIGINT, signal.SIGTERM)}
    if isinstance(failure, RuntimeError):
        with pytest.raises(RuntimeError, match="UI failed"):
            admin.main()
    else:
        assert admin.main() == (2 if failure else 0)
    assert all(signal.getsignal(sig) == handler for sig, handler in previous.items())
    quiet.assert_called_once()
    server_factory.assert_called_once()
    server.start.assert_called_once()
    server.stop.assert_called_once()
    if isinstance(failure, OSError):
        app_factory.assert_not_called()
        assert "bind failed" in capsys.readouterr().err
    else:
        assert app_factory.call_args.args[1] == 2
        app.run.assert_called_once()


def test_exclusive_modes(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["admin", "--tui", "--status"])
    with pytest.raises(SystemExit) as error:
        admin.main()
    assert error.value.code == 2
