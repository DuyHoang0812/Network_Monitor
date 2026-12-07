"""Plain periodic development diagnostics, deliberately independent of Textual."""

import logging

from network_monitor.admin.models import Overview


def configure_diagnostic_logging() -> None:
    """Keep full file logs; silence console chatter while status owns the terminal."""
    logger = logging.getLogger("network_monitor")
    for handler in logger.handlers:
        if isinstance(handler, logging.StreamHandler) and not isinstance(
            handler, logging.FileHandler
        ):
            handler.setLevel(logging.CRITICAL + 1)


def _number(value, unit=""):
    return "N/A" if value is None else f"{value:.1f}{unit}"


def _safe(value: str) -> str:
    # Remote/configured identifiers must not inject terminal control sequences.
    return "".join(c if c.isprintable() else "?" for c in value)


def render_status(view: Overview) -> str:
    summary = view.summary
    lines = [
        "NETWORK MONITOR — AGENT STATUS",
        f"Agents: {summary.total_agents} | Online: {summary.online_agents} | Offline: {summary.offline_agents}",
        "AGENT ID              STATUS    CPU        RAM        RX (B/s)      TX (B/s)",
    ]
    for row in view.agents:
        record = row.agent
        freshness = (
            "NOT AVAILABLE"
            if not row.metrics_available
            else "STALE"
            if row.stale
            else "FRESH"
        )
        age = "Never" if row.metrics_age is None else f"{row.metrics_age:.1f}s ago"
        lines.extend(
            [
                (
                    f"{_safe(record.agent_id):<21} {record.status:<9} "
                    f"{_number(row.cpu_percent, '%'):<10} {_number(row.ram_percent, '%'):<10} "
                    f"{_number(row.network_receive_bps):<13} {_number(row.network_transmit_bps)}"
                ),
                f"  {_safe(record.display_name)} | Metrics: {freshness} | Last received: {age} | History samples: {row.history_samples}",
            ]
        )
    return "\n".join(lines)
