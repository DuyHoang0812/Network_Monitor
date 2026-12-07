"""Remote resource panels; snapshot mappings are only read, never modified."""

from rich.text import Text
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import Static

from network_monitor.tui.formatting import (
    bit_rate,
    capacity_percent,
    frequency,
    load_average,
    network_speed,
    percentage,
    safe,
    storage,
)
from network_monitor.tui.widgets.charts import (
    CACHED,
    CPU,
    FREE,
    MEMORY,
    RX,
    SECONDARY,
    TX,
    USED,
    HistoryChart,
    usage_bar,
)


def bar_line(label, value, width, color, suffix=""):
    bar_width = max(1, width - len(label) - len(suffix) - 13)
    line = Text(f"{label} ")
    line.append(usage_bar(value, bar_width), style=color)
    line.append(f" {percentage(value)}{suffix}\n")
    return line


class ResourcePanel(Vertical):
    """Keep scroll containers and Static widgets mounted across refreshes."""

    section = ""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.data = {}
        self.stats = Static(classes="resource-stats", markup=False)

    def update_data(self, snapshot, history):
        self.data = snapshot.get(self.section, {})
        self.update_stats()
        for chart in self.query(HistoryChart):
            chart.set_history(history)

    def on_resize(self):
        if self.is_mounted:
            self.call_after_refresh(self.update_stats)

    @property
    def stats_width(self):
        return max(18, self.stats.size.width or 30)

    def update_stats(self):
        raise NotImplementedError


class CPUPanel(ResourcePanel):
    section = "cpu"

    def compose(self):
        self.border_title = "CPU"
        with Horizontal(classes="split"):
            yield HistoryChart(
                ("cpu_percent", "CPU history", CPU), maximum=100, id="cpu-history"
            )
            with VerticalScroll(id="cpu-scroll"):
                yield self.stats

    def update_stats(self):
        cpu, width = self.data, self.stats_width
        text = bar_line("CPU", cpu.get("usage_percent"), width, CPU)
        text.append(
            f"Logical: {safe(cpu.get('logical_cores'))}  Physical: {safe(cpu.get('physical_cores'))}\n"
        )
        text.append(f"Frequency: {frequency(cpu.get('frequency_current_mhz'))}\n")
        text.append(f"Load 1/5/15m: {load_average(cpu)}\n", style=SECONDARY)
        cores = cpu.get("per_core_percent")
        if cores is None:
            text.append("Per-core: N/A")
        else:
            columns = max(1, width // 20)
            rows = (len(cores) + columns - 1) // columns
            for row in range(rows):
                for column in range(columns):
                    index = row + column * rows
                    if index < len(cores):
                        value = cores[index]
                        text.append(f"C{index:<3} ")
                        text.append(
                            usage_bar(value, max(1, width // columns - 15)), style=CPU
                        )
                        text.append(f" {percentage(value):>6}  ")
                text.append("\n")
        self.stats.update(text)


class MemoryPanel(ResourcePanel):
    section = "memory"

    def compose(self):
        self.border_title = "Memory"
        with VerticalScroll():
            yield self.stats
        yield HistoryChart(
            ("ram_percent", "RAM history", MEMORY),
            maximum=100,
            classes="compact-history",
        )

    def update_stats(self):
        ram, swap = self.data.get("ram", {}), self.data.get("swap", {})
        total = ram.get("total_bytes")
        text = Text(f"Total RAM: {storage(total)}\n")
        for label, field, color in (
            ("Used", "used_bytes", USED),
            ("Available", "available_bytes", FREE),
            ("Cached", "cached_bytes", CACHED),
            ("Free", "free_bytes", MEMORY),
        ):
            value = ram.get(field)
            percent = (
                ram.get("usage_percent")
                if label == "Used"
                else capacity_percent(value, total)
            )
            text.append(
                bar_line(label, percent, self.stats_width, color, f" {storage(value)}")
            )
        if swap.get("total_bytes") == 0:
            text.append("Swap: Disabled")
        else:
            text.append(
                f"Swap: {storage(swap.get('used_bytes'))} / {storage(swap.get('total_bytes'))}\n"
            )
            text.append(
                bar_line("Used", swap.get("usage_percent"), self.stats_width, MEMORY)
            )
            text.append(f"Swap free: {storage(swap.get('free_bytes'))}")
        self.stats.update(text)


class DiskPanel(ResourcePanel):
    section = "disk"

    def compose(self):
        self.border_title = "Disks"
        with VerticalScroll():
            yield self.stats
        yield HistoryChart(
            ("disk_read_bps", "Read aggregate", RX),
            ("disk_write_bps", "Write aggregate", TX),
            classes="disk-history",
        )

    def update_stats(self):
        text = Text()
        partitions = self.data.get("partitions")
        if not partitions:
            text.append(
                "Partitions: N/A\n" if partitions is None else "No partitions\n"
            )
        for part in sorted(partitions or (), key=lambda p: p.get("mount_point") != "/"):
            text.append(
                f"{safe(part.get('mount_point'))}  {safe(part.get('filesystem_type'))}  {storage(part.get('total_bytes'))}\n"
            )
            text.append(f"{safe(part.get('device'))}\n", style=SECONDARY)
            text.append(
                bar_line(
                    "Used",
                    part.get("usage_percent"),
                    self.stats_width,
                    USED,
                    f" {storage(part.get('used_bytes'))}",
                )
            )
            text.append(
                bar_line(
                    "Free",
                    capacity_percent(part.get("free_bytes"), part.get("total_bytes")),
                    self.stats_width,
                    FREE,
                    f" {storage(part.get('free_bytes'))}",
                )
            )
        io = self.data.get("io", {})
        text.append("I/O aggregate (all disks)\n", style=SECONDARY)
        text.append(
            f"Read {network_speed(io.get('read_speed_bps'))} | Write {network_speed(io.get('write_speed_bps'))}\n"
        )
        text.append(
            f"Total read {storage(io.get('read_bytes'))} | written {storage(io.get('write_bytes'))}\n"
        )
        for name, device in (self.data.get("devices") or {}).items():
            text.append(
                f"Device {safe(name)}: R {network_speed(device.get('read_speed_bps'))} / W {network_speed(device.get('write_speed_bps'))}\n",
                style=SECONDARY,
            )
        self.stats.update(text)


class NetworkPanel(ResourcePanel):
    section = "network"

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.selected_interface = None  # None is aggregate All, never a remote name.

    def compose(self):
        self.border_title = "Network"
        with Horizontal(classes="split"):
            yield HistoryChart(
                ("network_receive_bps", "Download aggregate", RX),
                ("network_transmit_bps", "Upload aggregate", TX),
                mirrored=True,
                id="network-history",
            )
            with VerticalScroll(id="network-scroll"):
                yield self.stats

    @property
    def interface_names(self):
        return sorted({item["name"] for item in self.data.get("interfaces") or ()})

    def select_interface(self, direction):
        choices = [None, *self.interface_names]
        current = (
            self.selected_interface if self.selected_interface in choices else None
        )
        self.selected_interface = choices[
            (choices.index(current) + direction) % len(choices)
        ]
        self.update_stats()

    def update_stats(self):
        if self.selected_interface not in self.interface_names:
            self.selected_interface = None
        selected = next(
            (
                item
                for item in self.data.get("interfaces") or ()
                if item["name"] == self.selected_interface
            ),
            None,
        )
        net = selected if selected is not None else self.data.get("totals", {})
        text = Text(
            "All (aggregate)\n"
            if selected is None
            else f"Interface: {safe(self.selected_interface)}\n"
        )
        if selected is not None:
            addresses = selected.get("ipv4_addresses")
            status = {True: "UP", False: "DOWN", None: "N/A"}[selected.get("is_up")]
            text.append(
                f"IPv4: {', '.join(safe(a) for a in addresses) if addresses else 'N/A'}\n{status} | Link: {safe(selected.get('link_speed_mbps'))} Mbps\n",
                style=SECONDARY,
            )
        for label, field, total, color in (
            ("Download", "download_speed_bps", "bytes_received", RX),
            ("Upload", "upload_speed_bps", "bytes_sent", TX),
        ):
            text.append(
                f"{label}\n{network_speed(net.get(field))}\n{bit_rate(net.get(field))}\n",
                style=color,
            )
            text.append(f"Total: {storage(net.get(total))}\n")
        self.stats.update(text)
