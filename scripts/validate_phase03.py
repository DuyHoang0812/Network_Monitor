"""Real collector + TCP loopback benchmark, including Admin restart. Prints JSON."""

import argparse
import itertools
import json
import statistics
import threading
import time
from dataclasses import replace

import psutil

from network_monitor.admin.server import TCPServer
from network_monitor.agent.client import TCPClient
from network_monitor.agent.collector import SystemMetricsCollector
from network_monitor.common.config import ConnectionConfig
from network_monitor.common.protocol import encode_message


def run(seconds):
    received_times, sizes, memory, threads = [], [], [], []
    collection_errors = 0
    recovery = None
    restart_time = None

    def received(value):
        nonlocal recovery
        now = time.monotonic()
        received_times.append(now)
        sizes.append(len(encode_message(value)))
        if restart_time is not None and recovery is None:
            recovery = now - restart_time

    cfg = ConnectionConfig(host="127.0.0.1")
    server = TCPServer(cfg, {"benchmark"}, received).start(port=0)
    cfg = replace(cfg, port=server.address[1])
    client = TCPClient(cfg, "benchmark", "Runtime Benchmark").start()
    collector = SystemMetricsCollector("benchmark", "Runtime Benchmark", 1)
    stop = threading.Event()

    def collected(snapshot):
        nonlocal collection_errors
        collection_errors += len(snapshot.collection_errors)
        client.submit(snapshot)

    worker = threading.Thread(target=collector.run, args=(collected, stop))
    process = psutil.Process()
    cpu_start = process.cpu_times()
    started = time.monotonic()
    worker.start()
    previous_heartbeats = previous_errors = 0
    try:
        while time.monotonic() - started < seconds:
            elapsed = time.monotonic() - started
            if restart_time is None and elapsed >= seconds / 2:
                previous_heartbeats = server.heartbeats
                previous_errors = server.protocol_errors
                server.stop()
                stop.wait(2)
                restart_time = time.monotonic()
                server = TCPServer(cfg, {"benchmark"}, received).start()
            memory.append(process.memory_info().rss / 1024**2)
            threads.append(process.num_threads())
            stop.wait(0.2)
    finally:
        shutdown = time.monotonic()
        stop.set()
        worker.join(5)
        client.stop()
        server.stop()
    ended = time.monotonic()
    cpu_end = process.cpu_times()
    intervals = [b - a for a, b in itertools.pairwise(received_times)]
    assert sizes and recovery is not None and client.acks > 0
    assert not worker.is_alive() and not client.thread.is_alive() and not server.workers
    return {
        "duration_seconds": shutdown - started,
        "connection_seconds_last": client.connect_duration,
        "registration_seconds_last": client.registration_duration,
        "collected": client.collected,
        "sent": client.sent,
        "received": len(sizes),
        "dropped": client.dropped,
        "average_received_interval_seconds_including_restart": statistics.mean(
            intervals
        ),
        "average_json_payload_bytes": statistics.mean(sizes),
        "outbound_application_bytes_per_second": client.bytes_sent
        / (shutdown - started),
        "heartbeats_sent": client.heartbeats,
        "heartbeats_received": previous_heartbeats + server.heartbeats,
        "heartbeat_acknowledgements": client.acks,
        "connection_attempts": client.attempts,
        "reconnection_attempts": max(0, client.attempts - 1),
        "recovery_seconds": recovery,
        "protocol_errors": previous_errors + server.protocol_errors,
        "collection_errors": collection_errors,
        "combined_cpu_percent_one_core": (
            cpu_end.user + cpu_end.system - cpu_start.user - cpu_start.system
        )
        / (ended - started)
        * 100,
        "combined_rss_mib_min": min(memory),
        "combined_rss_mib_max": max(memory),
        "threads_min": min(threads),
        "threads_max": max(threads),
        "shutdown_seconds": ended - shutdown,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=float, default=300)
    args = parser.parse_args()
    if args.seconds < 10:
        parser.error("--seconds must be at least 10")
    print(json.dumps(run(args.seconds), indent=2))
