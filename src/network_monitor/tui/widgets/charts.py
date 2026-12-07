"""Small block charts. No interpolation, rate calculation or history ownership."""

from itertools import pairwise
from statistics import median

from rich.text import Text
from textual.widget import Widget

from network_monitor.tui.formatting import finite, network_speed

CPU = "#96ad89"
MEMORY = "#83b4b8"
USED = "#cf8989"
FREE = "#96ad89"
CACHED = "#c4b384"
RX = "#85a8ce"
TX = "#b39ac9"
SECONDARY = "#8e98a4"


def usage_bar(value, width, *, ascii_only=False):
    width = max(0, width)
    if not finite(value):
        return "N/A"
    count = round(max(0, min(100, value)) / 100 * width)
    full, empty = ("#", "-") if ascii_only else ("█", "░")
    return full * count + empty * (width - count)


def chart_columns(history, field, width):
    """Newest sample anchored right; one column per median reception interval.

    The collection cadence isn't transmitted. Infer it from positive intra-session
    deltas (1s for a single sample). Empty time buckets stay missing. A blank
    column before each new session makes even a fast reconnect visibly separate.
    """
    if width <= 0:
        return (), 1.0
    deltas = [
        b.received_monotonic - a.received_monotonic
        for a, b in pairwise(history)
        if a.session_id == b.session_id and b.received_monotonic > a.received_monotonic
    ]
    cadence = median(deltas) if deltas else 1.0
    columns = [None] * width
    if not history:
        return tuple(columns), cadence
    latest = history[-1].received_monotonic
    boundaries = set()
    for index, sample in enumerate(history):
        x = width - 1 - round((latest - sample.received_monotonic) / cadence)
        if 0 <= x < width:
            value = getattr(sample, field)
            columns[x] = max(0, value) if finite(value) else None
            if index and sample.session_id != history[index - 1].session_id:
                boundaries.add(x - 1)
    for x in boundaries:
        if 0 <= x < width:
            columns[x] = None
    return tuple(columns), cadence


def render_blocks(values, height, maximum=None, *, downward=False, ascii_only=False):
    """Render filled columns; zero is a baseline dot, missing is entirely blank."""
    if height <= 0:
        return (), 100.0 if maximum is not None else 1.0
    scale = (
        maximum
        if maximum is not None
        else max((value for value in values if finite(value)), default=0)
    )
    scale = max(scale, 1.0)
    rows = []
    for row in range(height):
        line = []
        for value in values:
            if not finite(value):
                line.append(" ")
                continue
            level = max(0.0, min(1.0, value / scale)) * height
            fraction = max(0.0, min(1.0, level - (height - row - 1)))
            if ascii_only:
                char = "#" if fraction > 0 else "." if row == height - 1 else " "
            else:
                char = " ▁▂▃▄▅▆▇█"[round(fraction * 8)]
                if char == " " and row == height - 1:
                    char = "·"
            line.append(char)
        rows.append("".join(line))
    if downward:
        rows = [
            line.translate(str.maketrans("▁▂▃▄▅▆▇", "▔▀▀▀▀▀▀"))
            for line in reversed(rows)
        ]
    return tuple(rows), scale


class HistoryChart(Widget):
    """One or two labelled series sharing the same bounded provider tuple."""

    def __init__(self, *series, maximum=None, mirrored=False, **kwargs):
        super().__init__(**kwargs)
        self.series = series  # (history field, label, semantic color)
        self.maximum = maximum
        self.mirrored = mirrored
        self.history = ()

    def set_history(self, history):
        self.history = history
        self.refresh()

    def render(self):
        width, height = self.content_size
        if width <= 0 or height <= 0:
            return Text("")
        result = Text()
        count = len(self.series)
        base, remainder = divmod(height, count)
        for index, (field, label, color) in enumerate(self.series):
            area = base + (index < remainder)
            if area <= 0:
                continue
            columns, cadence = chart_columns(self.history, field, width)
            lines, scale = render_blocks(
                columns,
                max(0, area - 1),
                self.maximum,
                downward=self.mirrored and index == 1,
            )
            limit = (
                f"{self.maximum:g}%"
                if self.maximum is not None
                else network_speed(scale)
            )
            empty = " | N/A" if not any(finite(v) for v in columns) else ""
            title = f"{label}  0–{limit} | {cadence:.2g}s/col{empty}"
            if self.mirrored and index == 1:
                title = title.ljust(width, "─")
            heading = Text(title, style=color, overflow="ellipsis", no_wrap=True)
            heading.truncate(width)
            result.append(heading)
            if lines:
                result.append("\n")
                result.append("\n".join(lines), style=color)
            if index != count - 1 and height > area:
                result.append("\n")
        return result
