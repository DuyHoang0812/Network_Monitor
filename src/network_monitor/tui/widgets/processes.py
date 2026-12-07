"""Full read-only process table, keyed by session, PID and creation time."""

from rich.text import Text
from textual.containers import Vertical
from textual.widgets import DataTable, Static

from network_monitor.tui.formatting import finite, percentage, safe, storage


def ordered_processes(items, mode="cpu"):
    field = "cpu_percent" if mode == "cpu" else "memory_percent"
    return sorted(
        items,
        key=lambda p: (
            not finite(p.get(field)),
            -p[field] if finite(p.get(field)) else 0,
            p["pid"],
        ),
    )


class ProcessView(Vertical):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.mode = "cpu"
        self.latest = None
        self.initialized = False
        self.table = DataTable(cursor_type="row", zebra_stripes=False)
        self.summary = Static(markup=False)

    def compose(self):
        yield self.summary
        yield self.table

    def on_mount(self):
        for key, label in (
            ("pid", "PID"),
            ("name", "NAME"),
            ("user", "USER"),
            ("cpu", "CPU%"),
            ("mem", "MEM%"),
            ("rss", "RSS"),
            ("status", "STATUS"),
        ):
            self.table.add_column(label, key=key)

    def set_snapshot(self, latest, *, force=False):
        if self.initialized and latest is self.latest and not force:
            return
        self.initialized = True
        self.latest = latest
        section = latest.snapshot.get("processes", {}) if latest else {}
        items = section.get("items")
        ordered = ordered_processes(items or (), self.mode)
        table = self.table
        old_index = table.cursor_row
        selected = (
            table.coordinate_to_cell_key(table.cursor_coordinate).row_key
            if table.row_count
            else None
        )
        scroll_x, scroll_y = table.scroll_x, table.scroll_y
        rows = {}
        for item in ordered:
            key = f"{latest.session_id}:{item['pid']}:{item.get('create_time')}"
            rows[key] = (
                item["pid"],
                Text(safe(item.get("name"))),
                Text(safe(item.get("username"))),
                Text(percentage(item.get("cpu_percent"))),
                Text(percentage(item.get("memory_percent"))),
                Text(storage(item.get("memory_rss_bytes"))),
                Text(safe(item.get("status"))),
            )
        existing = {key.value for key in table.rows}
        for key in existing - rows.keys():
            table.remove_row(key)
        for key, values in rows.items():
            if key not in existing:
                table.add_row(*values, key=key)
            else:
                for column, before, after in zip(
                    table.columns, table.get_row(key), values
                ):
                    if before != after:
                        table.update_cell(key, column, after, update_width=True)
        ranks = {values[0]: rank for rank, values in enumerate(rows.values())}
        table.sort("pid", key=lambda pid: ranks[pid])
        if table.row_count:
            index = (
                table.get_row_index(selected)
                if selected in table.rows
                else min(old_index, table.row_count - 1)
            )
            table.move_cursor(row=index, scroll=False)
        table.scroll_to(x=scroll_x, y=scroll_y, animate=False, force=True)
        state = "N/A" if items is None else str(len(items))
        self.summary.update(
            f"Processes: {state} | Sort: {self.mode.upper()} descending | c CPU | m Memory"
        )

    def sort_by(self, mode):
        if mode != self.mode:
            self.mode = mode
            self.set_snapshot(self.latest, force=True)
