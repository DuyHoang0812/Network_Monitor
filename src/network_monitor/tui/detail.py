"""Selected remote Agent dashboard. Transport lifecycle remains with Admin CLI."""

from typing import ClassVar

from rich.text import Text
from textual.binding import Binding
from textual.containers import Horizontal, VerticalScroll
from textual.screen import Screen
from textual.widgets import Static

from network_monitor.admin.provider import DataProvider
from network_monitor.tui.formatting import freshness, metrics_age, safe, uptime
from network_monitor.tui.widgets.charts import CACHED, FREE, SECONDARY, USED
from network_monitor.tui.widgets.processes import ProcessView
from network_monitor.tui.widgets.resources import (
    CPUPanel,
    DiskPanel,
    MemoryPanel,
    NetworkPanel,
)


class DetailScreen(Screen):
    BINDINGS: ClassVar = [
        Binding("q", "app.pop_screen", "Back", priority=True),
        Binding("p", "toggle_processes", "Processes", priority=True),
        ("left", "interface(-1)", "Previous interface"),
        ("right", "interface(1)", "Next interface"),
        ("c", "sort_processes('cpu')", "Sort CPU"),
        ("m", "sort_processes('memory')", "Sort memory"),
    ]

    def __init__(self, provider: DataProvider, agent_id: str):
        super().__init__()
        self.provider = provider
        self.agent_id = agent_id
        self.process_mode = False
        self.latest = None
        self.cpu = CPUPanel(id="cpu")
        self.memory = MemoryPanel(id="memory")
        self.disk = DiskPanel(id="disks")
        self.network = NetworkPanel(id="network")
        self.processes = ProcessView(id="processes")

    def compose(self):
        yield Static(id="detail-identity", markup=False)
        with VerticalScroll(id="dashboard"):
            yield self.cpu
            with Horizontal(id="middle-row"):
                yield self.memory
                yield self.disk
            yield self.network
        yield self.processes
        yield Static(id="detail-footer", classes="footer")

    def on_mount(self):
        self.processes.display = False
        self.refresh_detail()
        self.refresh_timer = self.set_interval(
            self.app.refresh_interval, self.refresh_detail
        )
        self.query_one("#cpu-scroll").focus()

    def on_resize(self, event):
        self.set_class(event.size.width < 100 or event.size.height < 30, "compact")
        self.set_class(event.size.width < 60, "narrow")

    def refresh_detail(self):
        # This public view captures identity, freshness, snapshot and history under
        # one Manager read. Never compose current data from independent reads.
        detail = self.provider.get_agent_detail(self.agent_id)
        self.latest = detail.latest
        row, record = detail.overview, detail.overview.agent
        snapshot = detail.latest.snapshot if detail.latest else {}
        system = snapshot.get("system", {})
        state = freshness(row)
        header = Text(f"NETWORK MONITOR / {safe(record.display_name)}  ")
        header.append(
            str(record.status), style=FREE if record.status == "ONLINE" else USED
        )
        header.append(" | ")
        header.append(
            state,
            style={"FRESH": FREE, "STALE": CACHED, "NOT AVAILABLE": SECONDARY}[state],
        )
        header.append(
            f"\n{safe(record.agent_id)} | {safe(system.get('hostname') or record.hostname)} | "
            f"{safe(system.get('os_name'))} {safe(system.get('os_version'))} | "
            f"Kernel: {safe(system.get('kernel_version'))} | "
            f"Uptime: {uptime(system.get('uptime_seconds'))} | Received: {metrics_age(row.metrics_age)}",
            style=SECONDARY,
        )
        self.query_one("#detail-identity", Static).update(header)
        if self.process_mode:
            self.processes.set_snapshot(detail.latest)
        else:
            for panel in (self.cpu, self.memory, self.disk, self.network):
                panel.update_data(snapshot, detail.history)
        self.query_one("#detail-footer", Static).update(
            "q Back | p Resources | c CPU | m Memory | Up/Down/PgUp/PgDn Scroll"
            if self.process_mode
            else "q Back | p Processes | ← → Interface | Tab Focus | ↑ ↓ Scroll"
        )

    def action_toggle_processes(self):
        self.process_mode = not self.process_mode
        self.query_one("#dashboard").display = not self.process_mode
        self.processes.display = self.process_mode
        self.refresh_detail()
        if self.process_mode:
            self.processes.table.focus()
        else:
            self.query_one("#cpu-scroll").focus()

    def action_interface(self, direction):
        if not self.process_mode:
            self.network.select_interface(direction)

    def action_sort_processes(self, mode):
        if self.process_mode:
            self.processes.sort_by(mode)

    def on_unmount(self):
        self.refresh_timer.stop()
