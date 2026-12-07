"""Registry, sessions and bounded metrics, owned by one short-lived state lock."""

import threading
import time
from collections import deque
from dataclasses import dataclass, replace

from network_monitor.admin.models import (
    AgentRecord,
    AgentStatus,
    HistorySample,
    StoredSnapshot,
)
from network_monitor.common.config import HostConfig, MonitorConfig
from network_monitor.common.events import EventType, SessionEvent


@dataclass
class _State:
    record: AgentRecord
    history: deque[HistorySample]
    latest: StoredSnapshot | None = None
    # One high-water mark, not an unbounded list of retired session identifiers.
    registered_monotonic: float = float("-inf")
    last_event_monotonic: float = float("-inf")
    last_session_id: str | None = None


@dataclass(frozen=True)
class StateView:
    record: AgentRecord
    latest: StoredSnapshot | None
    history: tuple[HistorySample, ...]
    history_samples: int


class MultiAgentManager:
    """Consumes *validated* TCPServer events, never transport internals.

    REGISTERED is authoritative: a newer accepted connection supersedes a retired
    connection whose disconnect callback may still be in flight. Rejected wire
    registrations never produce this event. Other events require active ownership.
    No socket, logging, serialization or user callback executes under _lock.
    """

    def __init__(
        self, hosts: tuple[HostConfig, ...], config: MonitorConfig | None = None
    ):
        self.config = config or MonitorConfig()
        self._lock = threading.Lock()
        self._states: dict[str, _State] = {}
        self._revision = 0
        seen = set()
        for host in hosts:
            if host.agent_id in seen:
                raise ValueError("Duplicate host ID")
            seen.add(host.agent_id)
            if host.enabled:
                self._states[host.agent_id] = _State(
                    AgentRecord(host.agent_id, host.name, host.metadata),
                    deque(maxlen=self.config.history_size),
                )
        self.allowed_ids = frozenset(self._states)

    def on_event(self, event: SessionEvent) -> bool:
        """Return False for unknown/disabled IDs, obsolete events or repeated cleanup."""
        # Prepare immutable data before the lock; freezing happened at event creation.
        stored = sample = None
        if event.kind == EventType.METRICS:
            p = event.envelope["payload"]
            if (
                event.envelope["agent_id"] != event.agent_id
                or p["agent_id"] != event.agent_id
            ):
                return False
            stored = StoredSnapshot(
                event.agent_id,
                event.session_id,
                p["timestamp"],
                event.occurred_at,
                event.monotonic_at,
                p,
            )
            sample = HistorySample.from_snapshot(stored)
        with self._lock:
            state = self._states.get(event.agent_id)
            if state is None:
                return False
            record = state.record
            if event.kind == EventType.REGISTERED:
                if (
                    event.monotonic_at <= state.registered_monotonic
                    or event.session_id == state.last_session_id
                ):
                    return False
                # Old disconnect can be stamped AFTER this registration but
                # delivered BEFORE it. Only compare registration generations;
                # last_event_monotonic orders events within the owned session.
                p = event.envelope["payload"]
                state.registered_monotonic = event.monotonic_at
                state.last_session_id = event.session_id
                record = replace(
                    record,
                    status=AgentStatus.ONLINE,
                    session_id=event.session_id,
                    reported_name=p["agent_name"],
                    hostname=p["hostname"],
                    connected_at=event.occurred_at,
                    disconnected_at=None,
                    last_heartbeat_at=None,
                    last_seen_at=event.occurred_at,
                    disconnect_reason=None,
                    registrations=record.registrations + 1,
                )
            else:
                if (
                    record.status != AgentStatus.ONLINE
                    or record.session_id != event.session_id
                    or event.monotonic_at < state.last_event_monotonic
                ):
                    return False
                if event.kind == EventType.HEARTBEAT:
                    record = replace(
                        record,
                        last_heartbeat_at=event.occurred_at,
                        last_seen_at=event.occurred_at,
                    )
                elif event.kind == EventType.METRICS:
                    state.latest = stored
                    state.history.append(sample)
                    record = replace(
                        record,
                        last_seen_at=event.occurred_at,
                        snapshots_received=record.snapshots_received + 1,
                    )
                elif event.kind == EventType.DISCONNECTED:
                    record = replace(
                        record,
                        status=AgentStatus.OFFLINE,
                        session_id=None,
                        disconnected_at=event.occurred_at,
                        disconnect_reason=event.reason,
                    )
                else:
                    return False
            state.last_event_monotonic = event.monotonic_at
            state.record = replace(record, revision=record.revision + 1)
            self._revision += 1
            return True

    def read(self, agent_id: str | None = None, *, include_history: bool = False):
        """Capture immutable references, counts and a single monotonic read time.

        Unknown ID raises KeyError; known hosts without metrics have latest=None.
        Full snapshot trees are shared read-only, never copied during reads.
        """
        with self._lock:
            states = (
                self._states.values() if agent_id is None else (self._states[agent_id],)
            )
            return (
                self._revision,
                time.monotonic(),
                tuple(
                    StateView(
                        state.record,
                        state.latest,
                        tuple(state.history) if include_history else (),
                        len(state.history),
                    )
                    for state in states
                ),
            )
