"""Chart calculations are pure and preserve missing reception-time buckets."""

from types import SimpleNamespace

import pytest

from network_monitor.tui.formatting import bit_rate, frequency, percentage, storage
from network_monitor.tui.widgets.charts import chart_columns, render_blocks, usage_bar


def sample(tick, value, session="a"):
    return SimpleNamespace(received_monotonic=tick, session_id=session, value=value)


def test_history_order_spacing_missing_and_sessions():
    history = tuple(sample(t, v) for t, v in ((0, 10), (1, 20), (2, None), (4, 40)))
    columns, cadence = chart_columns(history, "value", 5)
    assert cadence == 1
    assert columns == (10, 20, None, None, 40)
    assert [s.value for s in history] == [10, 20, None, 40]
    changed = (*history, sample(5, 50, "b"))
    assert chart_columns(changed, "value", 6)[0] == (10, 20, None, None, None, 50)
    assert chart_columns(changed, "value", 1)[0] == (50,)
    assert chart_columns(changed, "value", 0)[0] == ()


def test_empty_and_single_sample_are_not_repeated():
    assert chart_columns((), "value", 3)[0] == (None, None, None)
    assert chart_columns((sample(1, 0),), "value", 4)[0] == (None, None, None, 0)
    assert render_blocks((None, None), 2)[0] == ("  ", "  ")


@pytest.mark.parametrize("height", [0, 1, 4])
def test_fixed_dynamic_and_mirrored_scales(height):
    values = (None, 0, 50, 100)
    fixed, scale = render_blocks(values, height, 100)
    assert scale == 100
    assert len(fixed) == height
    assert all(len(line) == 4 and line[0] == " " for line in fixed)
    if height:
        assert fixed[-1][1] == "·"
        assert all(line[-1] == "█" for line in fixed)
        down, _ = render_blocks(values, height, 100, downward=True)
        assert down[0][1] == "·" and all(line[-1] == "█" for line in down)
    _, dynamic = render_blocks((0, 2**40), max(1, height))
    assert dynamic == 2**40
    assert render_blocks((0, 0), max(1, height))[1] == 1
    assert render_blocks((None, 10), height, ascii_only=True)[0] == tuple(
        " #" for _ in range(height)
    )


def test_usage_and_nonfinite_formatting():
    assert usage_bar(50, 8) == "████░░░░"
    assert usage_bar(0, 2) == "░░"
    assert usage_bar(200, 2, ascii_only=True) == "##"
    assert usage_bar(None, 5) == "N/A"
    assert usage_bar(50, 0) == ""
    assert percentage(float("nan")) == "N/A"
    assert storage(float("inf")) == "N/A"
    assert storage(0) == "0 B"
    assert storage(8 * 1024**3) == "8.00 GiB"
    assert frequency(3600) == "3.60 GHz"
    assert bit_rate(1024) == "8.0 Kibit/s"
