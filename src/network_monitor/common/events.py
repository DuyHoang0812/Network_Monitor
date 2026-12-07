"""Public, local lifecycle events; these are not wire protocol messages."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from types import MappingProxyType
from typing import Any


def freeze(value: Any) -> Any:
    """Detach JSON/TOML containers once, exposing only immutable descendants."""
    if isinstance(value, Mapping):
        return MappingProxyType({key: freeze(item) for key, item in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(freeze(item) for item in value)
    return value


class EventType(StrEnum):
    REGISTERED = "registered"
    HEARTBEAT = "heartbeat"
    METRICS = "metrics"
    DISCONNECTED = "disconnected"


@dataclass(frozen=True)
class SessionEvent:
    """Emitted synchronously in session order, after protocol validation.

    occurred_at and monotonic_at are Admin receive/event times. envelope is an
    immutable copy, isolated even from a legacy on_metrics callback's mutations.
    Only REGISTERED from the authoritative transport may replace a session.
    """

    kind: EventType
    agent_id: str
    session_id: str
    occurred_at: datetime
    monotonic_at: float
    envelope: Mapping[str, Any] | None = None
    reason: str | None = None

    def __post_init__(self):
        if self.envelope is not None:
            object.__setattr__(self, "envelope", freeze(self.envelope))
