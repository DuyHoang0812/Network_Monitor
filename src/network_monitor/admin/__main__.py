"""Admin transport CLI; signal handlers only assign a flag."""

import argparse
import signal
import sys
import time
from pathlib import Path

from network_monitor.admin.server import TCPServer
from network_monitor.common.config import (
    configure_logging,
    load_admin_logging,
    load_connection_config,
    load_hosts,
)


def main():
    parser = argparse.ArgumentParser(description="Network Monitor TCP Admin")
    parser.add_argument("--config", type=Path, default=Path("config/admin.toml"))
    parser.add_argument("--hosts", type=Path, default=Path("config/hosts.toml"))
    args = parser.parse_args()
    stopped = False

    def stop(*_):
        nonlocal stopped
        stopped = True

    previous = {
        sig: signal.signal(sig, stop) for sig in (signal.SIGINT, signal.SIGTERM)
    }
    server = None
    try:
        configure_logging(load_admin_logging(args.config))
        server = TCPServer(
            load_connection_config(args.config, admin=True), load_hosts(args.hosts)
        )
        server.start()
        while not stopped:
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
