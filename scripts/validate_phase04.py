"""Two real collectors/clients over loopback, bounded history and Agent recovery.

Print JSON to stdout; no report files. CPU/RAM measure the entire harness, not
isolated manager overhead. Aggregates are bounded regardless of run duration.
"""

import argparse
import json
import math
import threading
import time
from dataclasses import dataclass, replace

import psutil

from network_monitor.admin.manager import MultiAgentManager
from network_monitor.admin.provider import DataProvider
from network_monitor.admin.server import TCPServer
from network_monitor.agent.client import TCPClient
from network_monitor.agent.collector import SystemMetricsCollector
from network_monitor.common.config import ConnectionConfig, HostConfig, MonitorConfig
from network_monitor.common.events import EventType


@dataclass
class Measurements:
    count: int = 0
    total: float = 0
    minimum: float = math.inf
    maximum: float = -math.inf

    def add(self, value):
        self.count += 1
        self.total += value
        self.minimum = min(self.minimum, value)
        self.maximum = max(self.maximum, value)

    def report(self):
        return {
            "count": self.count,
            "mean": self.total / self.count if self.count else None,
            "min": self.minimum if self.count else None,
            "max": self.maximum if self.count else None,
        }


def run(seconds):
    if not math.isfinite(seconds) or seconds < 15:
        raise ValueError("seconds must be finite and at least 15")
    ids = ("server-01", "server-02")
    manager = MultiAgentManager(
        tuple(HostConfig(i, i) for i in ids), MonitorConfig(8, 5)
    )
    provider = DataProvider(manager)
    changed = threading.Condition()
    lock = threading.Lock()
    counts = dict.fromkeys(ids, 0)
    previous = dict.fromkeys(ids)
    intervals = {i: Measurements() for i in ids}
    sizes = Measurements()
    callback_latency = Measurements()
    provider_latency = Measurements()
    rss, thread_counts = Measurements(), Measurements()
    transitions = {
        "disconnect_requested": None,
        "disconnected": None,
        "restart_requested": None,
        "registered": None,
        "recovered": None,
    }
    collection_errors = 0

    def on_event(event):
        started = time.perf_counter()
        manager.on_event(event)
        elapsed = time.perf_counter() - started
        with lock:
            callback_latency.add(elapsed)
            if event.kind == EventType.METRICS:
                identity = event.agent_id
                counts[identity] += 1
                if previous[identity] is not None:
                    intervals[identity].add(event.monotonic_at - previous[identity])
                previous[identity] = event.monotonic_at
            if event.agent_id == ids[0]:
                if (
                    event.kind == EventType.DISCONNECTED
                    and transitions["disconnect_requested"] is not None
                    and transitions["disconnected"] is None
                ):
                    transitions["disconnected"] = event.monotonic_at
                if transitions["restart_requested"] is not None:
                    if (
                        event.kind == EventType.REGISTERED
                        and transitions["registered"] is None
                    ):
                        transitions["registered"] = event.monotonic_at
                    if (
                        event.kind == EventType.METRICS
                        and transitions["recovered"] is None
                    ):
                        transitions["recovered"] = event.monotonic_at
        with changed:
            changed.notify_all()

    def on_metrics(value):
        # Harness instrumentation only: exact JSON encoding used by the wire codec.
        length = len(
            json.dumps(
                value, ensure_ascii=False, allow_nan=False, separators=(",", ":")
            ).encode("utf-8")
        )
        with lock:
            sizes.add(length)

    def wait(predicate, timeout=8):
        with changed:
            if not changed.wait_for(predicate, timeout):
                raise AssertionError("Timed out waiting for application state")

    process = psutil.Process()
    baseline_threads = {t.ident for t in threading.enumerate()}
    baseline_fds = process.num_fds()
    cfg = ConnectionConfig()
    server = TCPServer(cfg, manager.allowed_ids, on_metrics, on_event=on_event).start(
        port=0
    )
    cfg = replace(cfg, port=server.address[1])
    clients, all_clients, collectors, stops, workers = [], [], [], [], []
    cpu_start = process.cpu_times()
    started = time.monotonic()
    phase = "initial"
    offline_snapshot = None
    other_count = 0
    max_history = 0
    active_before_shutdown = 0

    def start_agent(index):
        client = TCPClient(cfg, ids[index], ids[index]).start()
        stop = threading.Event()

        def collected(snapshot):
            nonlocal collection_errors
            with lock:
                collection_errors += len(snapshot.collection_errors)
            client.submit(snapshot)

        worker = threading.Thread(
            target=collectors[index].run,
            args=(collected, stop),
            name=f"collect-{ids[index]}",
        )
        if index < len(clients):
            clients[index], stops[index], workers[index] = client, stop, worker
        else:
            clients.append(client)
            stops.append(stop)
            workers.append(worker)
        all_clients.append(client)
        worker.start()

    try:
        assert provider.get_summary().offline_agents == 2
        assert provider.get_summary().agents_without_metrics == 2
        for index, identity in enumerate(ids):
            collectors.append(SystemMetricsCollector(identity, identity, 1.0))
            start_agent(index)
        while time.monotonic() - started < seconds:
            elapsed = time.monotonic() - started
            if phase == "initial" and elapsed >= seconds / 3:
                wait(
                    lambda: all(
                        a.agent.snapshots_received >= 2 for a in provider.list_agents()
                    )
                )
                assert provider.get_summary().online_agents == 2
                with lock:
                    transitions["disconnect_requested"] = time.monotonic()
                stops[0].set()
                workers[0].join(5)
                assert not workers[0].is_alive()
                clients[0].stop()
                wait(lambda: provider.get_agent_status(ids[0]) == "OFFLINE")
                offline_snapshot = provider.get_latest_snapshot(ids[0])
                assert offline_snapshot is not None and provider.get_agent(ids[0]).stale
                other_count = provider.get_agent(ids[1]).agent.snapshots_received
                phase = "offline"
                restore_at = time.monotonic() + 2
            if phase == "offline":
                assert provider.get_latest_snapshot(ids[0]) is offline_snapshot
                assert provider.get_agent(ids[0]).stale
                assert provider.get_agent_status(ids[1]) == "ONLINE"
                if time.monotonic() >= restore_at:
                    assert (
                        provider.get_agent(ids[1]).agent.snapshots_received
                        > other_count
                    )
                    with lock:
                        transitions["restart_requested"] = time.monotonic()
                    # Same collector and baselines, new Agent connection.
                    start_agent(0)
                    phase = "recovering"
            if phase == "recovering":
                row = provider.get_agent(ids[0])
                if (
                    row.agent.status == "ONLINE"
                    and row.metrics_available
                    and not row.stale
                ):
                    latest = provider.get_latest_snapshot(ids[0])
                    assert latest.session_id != offline_snapshot.session_id
                    history = provider.get_history(ids[0])
                    assert history[-1].session_id == latest.session_id
                    assert any(
                        s.session_id == offline_snapshot.session_id for s in history
                    )
                    phase = "recovered"
            begin = time.perf_counter()
            view = provider.get_overview()
            if (phase == "initial" and elapsed > 5) or phase == "recovered":
                assert all(
                    row.agent.status == "ONLINE"
                    and row.metrics_available
                    and not row.stale
                    for row in view.agents
                ), "Metrics stopped updating during normal operation"
            if phase in ("offline", "recovering"):
                other = provider.get_agent(ids[1])
                assert (
                    other.agent.status == "ONLINE"
                    and other.metrics_available
                    and not other.stale
                )
            for identity in ids:
                detail = provider.get_agent_detail(identity)
                assert len(detail.history) <= manager.config.history_size
                max_history = max(max_history, len(detail.history))
                if detail.latest is not None:
                    assert (
                        detail.history[-1].received_monotonic
                        == detail.latest.received_monotonic
                    )
                    assert detail.latest.agent_id == identity
            provider_latency.add(time.perf_counter() - begin)
            assert view.summary.total_agents == 2
            rss.add(process.memory_info().rss / 1024**2)
            thread_counts.add(process.num_threads())
            threading.Event().wait(
                min(0.1, max(0, seconds - (time.monotonic() - started)))
            )
        assert phase == "recovered", "Agent recovery not completed"
        assert provider.get_summary().online_agents == 2
        active_before_shutdown = provider.get_summary().online_agents
        # Enough samples must have arrived to exercise actual eviction.
        assert all(
            a.agent.snapshots_received > manager.config.history_size
            for a in provider.list_agents()
        )
        assert all(
            a.history_samples == manager.config.history_size
            for a in provider.list_agents()
        )
    finally:
        shutdown = time.monotonic()
        for stop in stops:
            stop.set()
        for worker in workers:
            worker.join(5)
        for client in all_clients:
            client.stop()
        server.stop()
    ended = time.monotonic()
    cpu_end = process.cpu_times()
    assert all(not w.is_alive() for w in workers)
    assert all(not c.thread.is_alive() for c in all_clients)
    assert not server.workers and not server.sessions and not server.thread.is_alive()
    assert {t.ident for t in threading.enumerate()} == baseline_threads
    assert process.num_fds() == baseline_fds
    assert server.protocol_errors == server.callback_errors == 0
    assert server.received == sum(counts.values()) == sizes.count
    assert provider.get_summary().offline_agents == 2
    duration = shutdown - started
    per_agent = {}
    for identity in ids:
        assert counts[identity] == provider.get_agent(identity).agent.snapshots_received
        selected = [c for c in all_clients if c.agent_id == identity]
        per_agent[identity] = {
            "collected": sum(c.collected for c in selected),
            "sent": sum(c.sent for c in selected),
            "received": counts[identity],
            "dropped": sum(c.dropped for c in selected),
            "average_received_interval_seconds_including_outage": intervals[
                identity
            ].report()["mean"],
            "history_samples": len(provider.get_history(identity)),
            "registrations": provider.get_agent(identity).agent.registrations,
        }
    return {
        "duration_seconds": duration,
        "total_agents": 2,
        "successful_registrations": sum(
            a.agent.registrations for a in provider.list_agents()
        ),
        "active_sessions_before_shutdown": active_before_shutdown,
        "active_sessions_after_shutdown": provider.get_summary().online_agents,
        "agents": per_agent,
        "average_json_payload_bytes": sizes.report()["mean"],
        "received_metrics_json_bytes_per_second": sizes.total / duration,
        "client_application_bytes_per_second_including_framing_and_control": sum(
            c.bytes_sent for c in all_clients
        )
        / duration,
        "disconnect_detection_seconds": transitions["disconnected"]
        - transitions["disconnect_requested"],
        "reconnection_registration_seconds": transitions["registered"]
        - transitions["restart_requested"],
        "reconnection_first_metrics_seconds": transitions["recovered"]
        - transitions["restart_requested"],
        "max_history_size_observed": max_history,
        "history_size_limit": manager.config.history_size,
        "provider_overview_plus_two_details_seconds": provider_latency.report(),
        "manager_event_callback_seconds_excluding_freeze": callback_latency.report(),
        "protocol_errors": server.protocol_errors,
        "application_callback_errors": server.callback_errors,
        "collection_error_entries": collection_errors,
        "combined_cpu_percent_one_logical_core": (
            cpu_end.user + cpu_end.system - cpu_start.user - cpu_start.system
        )
        / (ended - started)
        * 100,
        "combined_rss_mib": rss.report(),
        "combined_threads": thread_counts.report(),
        "shutdown_seconds": ended - shutdown,
        "thread_and_fd_cleanup_verified": True,
        "scope": "Entire harness, two collectors, two client transports and Admin. Manager latency is wall time including lock contention; isolated manager CPU/RAM are not measured. Payload instrumentation adds JSON encoding work. Agent 01 is stopped and restarted; automatic reconnect on Admin restart is covered by integration tests.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=float, default=300)
    args = parser.parse_args()
    if not math.isfinite(args.seconds) or args.seconds < 15:
        parser.error("--seconds must be finite and at least 15")
    print(json.dumps(run(args.seconds), indent=2))


if __name__ == "__main__":
    main()
