"""Small shared helpers for best-effort collection and bounded error logging."""

import logging
import math
import time
from collections.abc import Callable
from typing import TypeVar

T = TypeVar("T")
logger = logging.getLogger(__name__)


class Diagnostics:
    def __init__(self) -> None:
        self.errors: dict[str, str] = {}
        self._last_log: dict[str, float] = {}

    def begin(self) -> None:
        self.errors = {}

    def report(self, key: str, message: str) -> None:
        # Keys are categories, never individual PIDs, to keep long-running state bounded.
        self.errors[key] = message
        now = time.monotonic()
        if now - self._last_log.get(key, float("-inf")) >= 60:
            logger.warning("%s: %s", key, message)
            self._last_log[key] = now

    def attempt(self, key: str, call: Callable[[], T], default: T) -> T:
        try:
            return call()
        except Exception as exc:  # noqa: BLE001 -- recover at the component boundary
            # Component boundary: isolate even unexpected provider errors, not exits.
            self.report(key, f"{type(exc).__name__}: {exc}")
            return default


def rate(current: int, previous: int | None, elapsed: float) -> float | None:
    if (
        previous is None
        or not math.isfinite(elapsed)
        or elapsed <= 0
        or current < previous
    ):
        return None
    return (current - previous) / elapsed
