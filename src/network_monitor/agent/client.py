"""Latest-only snapshot buffering, one sender and one receiver per connection."""

import errno
import logging
import select
import socket
import threading
import time
from contextlib import suppress
from enum import StrEnum

from network_monitor.common.protocol import (
    close_socket,
    message,
    recv_message,
    require,
    send_message,
)

logger = logging.getLogger(__name__)


class ConnectionState(StrEnum):
    DISCONNECTED = "disconnected"
    CONNECTING = "connecting"
    REGISTERING = "registering"
    CONNECTED = "connected"
    STOPPING = "stopping"
    STOPPED = "stopped"


class TCPClient:
    def __init__(self, config, agent_id, agent_name):
        self.config, self.agent_id, self.agent_name = config, agent_id, agent_name
        self.stop_event = threading.Event()
        self.lock = threading.Lock()
        self.latest = None
        self.socket = None
        self.state = ConnectionState.DISCONNECTED
        self.collected = self.sent = self.dropped = self.heartbeats = self.acks = (
            self.attempts
        ) = 0
        self.bytes_sent = 0
        self.connect_duration = self.registration_duration = None

    def submit(self, snapshot):
        with self.lock:
            self.collected += 1
            if self.latest is not None:
                self.dropped += 1
            self.latest = snapshot

    def start(self):
        self.thread = threading.Thread(target=self._run, name="tcp-client")
        self.thread.start()
        return self

    def stop(self):
        state = self.state
        self.state = ConnectionState.STOPPING
        self.stop_event.set()
        with self.lock:
            if self.socket and state in (
                ConnectionState.CONNECTING,
                ConnectionState.REGISTERING,
            ):
                close_socket(self.socket)
        self.thread.join(self.config.io_timeout + 3)

    def _send(self, sock, kind, payload=None):
        self.bytes_sent += send_message(
            sock, message(kind, self.agent_id, payload), self.config.max_message_size
        )

    def _receive(self, sock, failed):
        try:
            while not self.stop_event.is_set() and not failed.is_set():
                value = recv_message(
                    sock,
                    self.last_ack + self.config.heartbeat_timeout,
                    self.config.max_message_size,
                )
                require(
                    value["agent_id"] == self.agent_id
                    and value["type"] == "heartbeat_ack"
                )
                self.last_ack = time.monotonic()
                self.acks += 1
        except (OSError, EOFError, ValueError):
            failed.set()

    def _connect(self, sock):
        # Numeric IPv4 avoids an uninterruptible system DNS lookup in this worker.
        socket.inet_pton(socket.AF_INET, self.config.host)
        sock.setblocking(False)
        result = sock.connect_ex((self.config.host, self.config.port))
        if result not in (0, errno.EINPROGRESS, errno.EWOULDBLOCK):
            raise OSError(result, "Connect failed")
        deadline = time.monotonic() + self.config.connect_timeout
        while not self.stop_event.is_set():
            if time.monotonic() >= deadline:
                raise TimeoutError("Connect timeout")
            if select.select([], [sock], [sock], 0.1)[1]:
                error = sock.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)
                if error:
                    raise OSError(error, "Connect failed")
                sock.settimeout(self.config.io_timeout)
                return
        raise OSError("Stopping")

    def _run(self):
        while not self.stop_event.is_set():
            sock = socket.socket()
            with self.lock:
                self.socket = sock
            receiver = None
            failed = threading.Event()
            try:
                self.state = ConnectionState.CONNECTING
                self.attempts += 1
                started = time.monotonic()
                self._connect(sock)
                self.connect_duration = time.monotonic() - started
                self.state = ConnectionState.REGISTERING
                started = time.monotonic()
                self._send(
                    sock,
                    "register",
                    {
                        "agent_name": self.agent_name,
                        "hostname": socket.gethostname(),
                        "schema_version": 1,
                    },
                )
                # Poll readiness so shutdown while awaiting registration is immediate.
                while not select.select([sock], [], [], 0.1)[0]:
                    if (
                        self.stop_event.is_set()
                        or time.monotonic() - started
                        >= self.config.registration_timeout
                    ):
                        raise TimeoutError("Registration timeout or shutdown")
                value = recv_message(
                    sock,
                    started + self.config.registration_timeout,
                    self.config.max_message_size,
                )
                require(
                    value["type"] == "register_ack"
                    and value["agent_id"] == self.agent_id
                    and value["payload"]["accepted"],
                    detail="Registration rejected or invalid acknowledgement",
                )
                self.registration_duration = time.monotonic() - started
                self.state = ConnectionState.CONNECTED
                logger.info("Registered with Admin: %s", self.agent_id)
                self.last_ack = time.monotonic()
                receiver = threading.Thread(
                    target=self._receive, args=(sock, failed), name="tcp-acks"
                )
                receiver.start()
                heartbeat = time.monotonic()
                while not self.stop_event.is_set() and not failed.is_set():
                    now = time.monotonic()
                    if now - self.last_ack >= self.config.heartbeat_timeout:
                        raise TimeoutError("Heartbeat acknowledgement timeout")
                    if now >= heartbeat:
                        self._send(sock, "heartbeat")
                        self.heartbeats += 1
                        heartbeat = now + self.config.heartbeat_interval
                    with self.lock:
                        snapshot, self.latest = self.latest, None
                    if snapshot is not None:
                        try:
                            self._send(sock, "metrics", snapshot.to_dict())
                            self.sent += 1
                        except (OSError, ValueError):
                            self.dropped += 1
                            raise
                    self.stop_event.wait(0.02)
                if self.stop_event.is_set():
                    with suppress(OSError, ValueError):
                        self._send(sock, "disconnect")
            except (OSError, EOFError, ValueError) as exc:
                logger.warning(
                    "Connection unavailable: %s; retry in %.2fs",
                    exc,
                    self.config.reconnect_interval,
                )
            finally:
                failed.set()
                with self.lock:
                    close_socket(sock)
                    self.socket = None
                if receiver:
                    receiver.join(2)
                self.state = ConnectionState.DISCONNECTED
            self.stop_event.wait(self.config.reconnect_interval)
        self.state = ConnectionState.STOPPED
