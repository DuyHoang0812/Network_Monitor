"""Read-only Textual presentation. Networking is owned exclusively by Admin CLI."""

import math
from typing import ClassVar

from rich.text import Text
from textual.app import App, ComposeResult
from textual.screen import Screen
from textual.widgets import ListItem, ListView, Static

from network_monitor.admin.models import AgentOverview
from network_monitor.admin.provider import DataProvider
from network_monitor.tui.formatting import (
    disk_usage,
    freshness,
    metrics_age,
    network_speed,
    percentage,
    safe,
    uptime,
)


class ServerItem(ListItem):
    def __init__(self, row: AgentOverview):
        super().__init__()
        self.agent_id = row.agent.agent_id
        self.row = row
        self.content = Static()

    def compose(self) -> ComposeResult:
        yield self.content

    def on_mount(self):
        self.update_row(self.row)

    def watch_highlighted(self, value: bool):
        self.update_row(self.row)

    def update_row(self, row: AgentOverview):
        self.row = row
        record = row.agent
        text = Text(f"{'>' if self.highlighted else ' '} {safe(record.display_name)}  ")
        text.append(
            str(record.status), style="green" if record.status == "ONLINE" else "red"
        )
        text.append(
            f"\n  {safe(record.agent_id)} | {safe(record.hostname)}\n", style="grey70"
        )
        text.append(
            f"CPU: {percentage(row.cpu_percent)}   RAM: {percentage(row.ram_percent)}   "
            f"DISK: {disk_usage(row.disk_partitions)}   "
            f"RX: {network_speed(row.network_receive_bps)}   TX: {network_speed(row.network_transmit_bps)}\n"
            f"Uptime: {uptime(row.uptime_seconds)}   Processes: {safe(row.process_count)}   Metrics: "
        )
        state = freshness(row)
        text.append(
            state,
            style={"STALE": "yellow", "FRESH": "green", "NOT AVAILABLE": "grey70"}[
                state
            ],
        )
        text.append(f"   Received: {metrics_age(row.metrics_age)}")
        self.content.update(text)


class DetailScreen(Screen):
    BINDINGS: ClassVar = [("q", "app.pop_screen", "Back")]

    def __init__(self, provider: DataProvider, agent_id: str):
        super().__init__()
        self.provider = provider
        self.agent_id = agent_id

    def compose(self):
        yield Static("NETWORK MONITOR — Server Detail", classes="header")
        yield Static(id="detail")
        yield Static("q Back", classes="footer")

    def on_mount(self):
        self.update_identity()
        self.set_interval(self.app.refresh_interval, self.update_identity)

    def update_identity(self):
        row = self.provider.get_agent(self.agent_id)
        self.query_one("#detail", Static).update(
            Text(
                f"Agent: {safe(row.agent.display_name)}\nAgent ID: {safe(self.agent_id)}\n"
                f"Status: {row.agent.status}\n\nFull Server Detail Dashboard\n"
                "will be implemented in Phase 06."
            )
        )


class OverviewScreen(Screen):
    BINDINGS: ClassVar = [("q", "app.quit", "Quit")]

    def __init__(self, provider: DataProvider):
        super().__init__()
        self.provider = provider
        self.selected_agent_id: str | None = None
        self.items_by_id: dict[str, ServerItem] = {}

    def compose(self):
        view = self.provider.get_overview()
        yield Static("NETWORK MONITOR — Server Overview", classes="header")
        yield Static(id="summary")
        items = [ServerItem(row) for row in view.agents]
        self.items_by_id = {item.agent_id: item for item in items}
        yield ListView(*items, id="servers")
        yield Static(
            "No monitoring agents configured.\nCheck config/hosts.toml.", id="empty"
        )
        yield Static("↑ ↓ Navigate | Enter Details | q Quit", classes="footer")

    def on_mount(self):
        self.refresh_overview()
        self.query_one(ListView).focus()
        self.refresh_timer = self.set_interval(
            self.app.refresh_interval, self.refresh_overview
        )

    def refresh_overview(self):
        view = self.provider.get_overview()
        summary = view.summary
        self.query_one("#summary", Static).update(
            f"Agents: {summary.total_agents} | Online: {summary.online_agents} | "
            f"Offline: {summary.offline_agents} | Stale: {summary.agents_with_stale_metrics}"
        )
        self.query_one("#empty").display = not view.agents
        self.query_one(ListView).display = bool(view.agents)
        # Registry is fixed for an Admin session. Keep widget identity and scroll offset.
        for row in view.agents:
            self.items_by_id[row.agent.agent_id].update_row(row)

    def on_list_view_highlighted(self, event: ListView.Highlighted):
        self.selected_agent_id = event.item.agent_id if event.item else None

    def on_list_view_selected(self, event: ListView.Selected):
        self.app.push_screen(DetailScreen(self.provider, event.item.agent_id))

    def on_unmount(self):
        self.refresh_timer.stop()


class NetworkMonitorApp(App):
    CSS_PATH = "styles.tcss"
    BINDINGS: ClassVar = [("ctrl+c", "quit", "Quit")]

    def __init__(self, provider: DataProvider, refresh_interval: float = 1.0):
        if not math.isfinite(refresh_interval) or refresh_interval <= 0:
            raise ValueError("refresh_interval must be finite and positive")
        super().__init__()
        self.provider = provider
        self.refresh_interval = refresh_interval

    def on_mount(self):
        self.push_screen(OverviewScreen(self.provider))
