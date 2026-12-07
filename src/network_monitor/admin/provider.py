"""Read-only presentation API; each call captures one consistent application view."""

from network_monitor.admin.manager import MultiAgentManager, StateView
from network_monitor.admin.models import (
    AgentDetail,
    AgentOverview,
    AgentStatus,
    GlobalSummary,
    Overview,
)


class DataProvider:
    def __init__(self, manager: MultiAgentManager):
        self._manager = manager

    def _overview(self, state: StateView, now: float) -> AgentOverview:
        latest, record = state.latest, state.record
        age = None if latest is None else max(0.0, now - latest.received_monotonic)
        stale = latest is not None and (
            record.status == AgentStatus.OFFLINE
            or latest.session_id != record.session_id
            or age >= self._manager.config.metrics_stale_after
        )
        values = {}
        if latest is not None:
            p = latest.snapshot
            values = {
                "cpu_percent": p["cpu"]["usage_percent"],
                "ram_percent": p["memory"]["ram"]["usage_percent"],
                "disk_partitions": p["disk"]["partitions"],
                "network_receive_bps": p["network"]["totals"]["download_speed_bps"],
                "network_transmit_bps": p["network"]["totals"]["upload_speed_bps"],
                "uptime_seconds": p["system"]["uptime_seconds"],
                "process_count": p["processes"]["total_processes"],
            }
        return AgentOverview(
            record,
            latest is not None,
            stale,
            age,
            latest.received_at if latest else None,
            latest.snapshot_timestamp if latest else None,
            state.history_samples,
            **values,
        )

    def get_overview(self) -> Overview:
        revision, now, states = self._manager.read()
        agents = tuple(self._overview(state, now) for state in states)
        online = sum(a.agent.status == AgentStatus.ONLINE for a in agents)
        available = sum(a.metrics_available for a in agents)
        return Overview(
            revision,
            now,
            agents,
            GlobalSummary(
                len(agents),
                online,
                len(agents) - online,
                available,
                len(agents) - available,
                sum(a.stale for a in agents),
            ),
        )

    def list_agents(self) -> tuple[AgentOverview, ...]:
        return self.get_overview().agents

    def get_agent(self, agent_id: str) -> AgentOverview:
        _, now, states = self._manager.read(agent_id)
        return self._overview(states[0], now)

    def get_agent_detail(self, agent_id: str) -> AgentDetail:
        _, now, states = self._manager.read(agent_id, include_history=True)
        state = states[0]
        return AgentDetail(self._overview(state, now), state.latest, state.history)

    def get_latest_snapshot(self, agent_id: str):
        return self._manager.read(agent_id)[2][0].latest

    def get_history(self, agent_id: str):
        return self._manager.read(agent_id, include_history=True)[2][0].history

    def get_agent_status(self, agent_id: str) -> AgentStatus:
        return self._manager.read(agent_id)[2][0].record.status

    def get_summary(self) -> GlobalSummary:
        return self.get_overview().summary
