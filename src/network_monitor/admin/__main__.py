"""Admin CLI owns transport lifecycle for server, diagnostics and TUI modes."""

import argparse
import math
import signal
import sys
import time
from pathlib import Path

from network_monitor.admin.diagnostics import (
    configure_diagnostic_logging,
    render_status,
)
from network_monitor.admin.manager import MultiAgentManager
from network_monitor.admin.provider import DataProvider
from network_monitor.admin.server import TCPServer
from network_monitor.common.config import (
    configure_logging,
    load_admin_logging,
    load_connection_config,
    load_host_configs,
    load_monitor_config,
)


def main():
    parser = argparse.ArgumentParser(description="Network Monitor TCP Admin")
    parser.add_argument("--config", type=Path, default=Path("config/admin.toml"))
    parser.add_argument("--hosts", type=Path, default=Path("config/hosts.toml"))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--status", action="store_true", help="Print periodic Agent diagnostics"
    )
    mode.add_argument("--tui", action="store_true", help="Open Server Overview")
    parser.add_argument("--refresh-interval", type=float, default=1.0)
    args = parser.parse_args()
    if not math.isfinite(args.refresh_interval) or args.refresh_interval <= 0:
        parser.error("--refresh-interval must be finite and positive")
    stopped = False

    def stop(*_):
        nonlocal stopped
        stopped = True

    previous = {
        sig: signal.signal(sig, stop) for sig in (signal.SIGINT, signal.SIGTERM)
    }
    server = None
    app = None
    try:
        configure_logging(load_admin_logging(args.config))
        manager = MultiAgentManager(
            load_host_configs(args.hosts), load_monitor_config(args.config)
        )
        provider = DataProvider(manager)
        server = TCPServer(
            load_connection_config(args.config, admin=True),
            manager.allowed_ids,
            on_event=manager.on_event,
        )
        if args.status or args.tui:
            configure_diagnostic_logging()
        server.start()
        if args.tui:
            from network_monitor.tui.app import NetworkMonitorApp

            app = NetworkMonitorApp(provider, args.refresh_interval)
            # Textual owns Ctrl+C; SIGTERM requests exit on its event loop.
            signal.signal(signal.SIGINT, signal.default_int_handler)
            signal.signal(signal.SIGTERM, lambda *_: app.exit())
            app.run()
            return 0
        next_refresh = 0.0
        while not stopped:
            if args.status and time.monotonic() >= next_refresh:
                print(render_status(provider.get_overview()), flush=True)
                next_refresh = time.monotonic() + args.refresh_interval
            time.sleep(0.1)
    except (OSError, ValueError, TypeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    finally:
        if server and hasattr(server, "thread"):
            server.stop()
        for sig, handler in previous.items():
            signal.signal(sig, handler)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
