import sys
from pathlib import Path

import pytest

from network_monitor.agent import __main__ as cli
from network_monitor.common.models import SystemMetricsSnapshot


@pytest.mark.parametrize(
    "error,code", [(KeyboardInterrupt(), 0), (RuntimeError("failed"), 1)]
)
def test_cli_runtime_exceptions(monkeypatch, tmp_path, error, code):
    config = tmp_path / "agent.toml"
    config.write_text('[agent]\nid="test"\nname="Test"\n[collector]\ninterval=0.01\n')
    monkeypatch.setattr(sys, "argv", ["agent", "--config", str(config)])
    monkeypatch.setattr(cli, "configure_logging", lambda config: None)

    def fail(*args):
        raise error

    monkeypatch.setattr(cli, "SystemMetricsCollector", fail)
    assert cli.main() == code


def test_invalid_config_exit(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(sys, "argv", ["agent", "--config", str(tmp_path / "missing")])
    assert cli.main() == 2
    captured = capsys.readouterr()
    assert captured.out == "" and "ERROR" in captured.err


def test_summary_unavailable_and_zero():
    snapshot = SystemMetricsSnapshot("id", "Name", "UTC")
    assert "N/A" in cli.summary(snapshot)
    snapshot.cpu.usage_percent = 0.0
    assert "CPU 0.0%" in cli.summary(snapshot)
    assert isinstance(cli.Path("config/agent.toml"), Path)


@pytest.mark.parametrize("json_mode", [True, False])
def test_successful_once_callback(monkeypatch, tmp_path, capsys, json_mode):
    config = tmp_path / "agent.toml"
    config.write_text('[agent]\nid="test"\nname="Test"\n[collector]\ninterval=0.01\n')
    argv = ["agent", "--config", str(config), "--once"]
    if json_mode:
        argv.append("--json")
    monkeypatch.setattr(sys, "argv", argv)
    monkeypatch.setattr(cli, "configure_logging", lambda config: None)

    class Collector:
        def __init__(self, agent_id, agent_name, interval):
            assert interval == 0.01
            self.snapshot = SystemMetricsSnapshot(
                agent_id, agent_name, "2026-01-01T00:00:00+00:00"
            )

        def run(self, callback, stop):
            callback(self.snapshot)
            assert stop.is_set()

    monkeypatch.setattr(cli, "SystemMetricsCollector", Collector)
    assert cli.main() == 0
    output = capsys.readouterr().out
    assert len(output.splitlines()) == 1
    if json_mode:
        import json

        assert json.loads(output)["agent_id"] == "test"
    else:
        assert "CPU N/A" in output


def test_sigint_does_not_reenter_interrupted_event(monkeypatch, tmp_path):
    from unittest.mock import Mock

    config = tmp_path / "agent.toml"
    config.write_text('[agent]\nid="test"\nname="Test"\n[collector]\ninterval=0.01\n')
    monkeypatch.setattr(sys, "argv", ["agent", "--config", str(config)])
    monkeypatch.setattr(cli, "configure_logging", lambda config: None)
    stop = Mock()
    stop.set.side_effect = AssertionError(
        "Interrupted Event lock must not be reacquired"
    )
    monkeypatch.setattr(cli, "_AgentStopEvent", lambda: stop)

    class Collector:
        def __init__(self, *args):
            pass

        def run(self, callback, event):
            assert event is stop
            raise KeyboardInterrupt

    monkeypatch.setattr(cli, "SystemMetricsCollector", Collector)
    assert cli.main() == 0
    stop.set.assert_not_called()


def test_sigint_flag_does_not_acquire_event_lock():
    stop = cli._AgentStopEvent()
    stop.interrupted = True
    assert stop.is_set() and stop.wait(10)
    stop.interrupted = False
    assert not stop.is_set() and not stop.wait(0)
    stop.set()
    assert stop.is_set() and stop.wait(0)


def test_signal_handler_and_restoration(monkeypatch, tmp_path):
    from unittest.mock import Mock

    config = tmp_path / "agent.toml"
    config.write_text('[agent]\nid="test"\nname="Test"\n[collector]\ninterval=0.01\n')
    monkeypatch.setattr(sys, "argv", ["agent", "--config", str(config)])
    monkeypatch.setattr(cli, "configure_logging", lambda config: None)
    previous = cli.signal.getsignal(cli.signal.SIGINT)

    class Collector:
        def __init__(self, *args):
            pass

        def run(self, callback, event):
            event.set = Mock(
                side_effect=AssertionError("Signal must not take Event lock")
            )
            cli.signal.getsignal(cli.signal.SIGINT)(cli.signal.SIGINT, None)
            assert event.interrupted and event.wait(1)
            event.set.assert_not_called()

    monkeypatch.setattr(cli, "SystemMetricsCollector", Collector)
    assert cli.main() == 0
    assert cli.signal.getsignal(cli.signal.SIGINT) == previous
