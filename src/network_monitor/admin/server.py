"""Bounded transport sessions; callbacks are the Phase 04 extension point."""

import logging
import socket
import threading
import time
from contextlib import suppress

from network_monitor.common.protocol import (
    ProtocolError,
    close_socket,
    message,
    recv_message,
    require,
    send_message,
)

logger = logging.getLogger(__name__)


class TCPServer:
    def __init__(self, config, allowed_ids, on_metrics=None):
        self.config = config
        self.allowed_ids = frozenset(allowed_ids)
        self.on_metrics = on_metrics or (lambda value: None)
        self.stop_event = threading.Event()
        self.lock = threading.Lock()
        self.sessions = {}
        self.workers = {}
        self.received = self.heartbeats = self.protocol_errors = 0

    def start(self, *, port=None):
        self.stop_event.clear()
        self.listener = socket.socket()
        self.listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            self.listener.bind(
                (self.config.host, self.config.port if port is None else port)
            )
            self.listener.listen(self.config.backlog)
        except OSError:
            self.listener.close()
            raise
        self.listener.settimeout(0.2)
        self.address = self.listener.getsockname()
        self.thread = threading.Thread(target=self._accept, name="tcp-accept")
        self.thread.start()
        logger.info("Server listening on %s:%s", *self.address)
        return self

    def _accept(self):
        while not self.stop_event.is_set():
            try:
                sock, address = self.listener.accept()
            except TimeoutError:
                continue
            except OSError:
                break
            sock.settimeout(self.config.io_timeout)
            with self.lock:
                if (
                    len(self.workers) >= self.config.max_connections
                    or self.stop_event.is_set()
                ):
                    close_socket(sock)
                    continue
                worker = threading.Thread(
                    target=self._handle, args=(sock,), name="tcp-session"
                )
                self.workers[sock] = worker
                worker.start()
            logger.info("Agent connected: %s", address)

    def _send(self, sock, kind, identity, payload=None):
        send_message(
            sock, message(kind, identity, payload), self.config.max_message_size
        )

    def _handle(self, sock):
        identity = None
        try:
            value = recv_message(
                sock,
                time.monotonic() + self.config.registration_timeout,
                self.config.max_message_size,
            )
            require(
                value["type"] == "register", "registration_required", "Register first"
            )
            identity = value["agent_id"]
            with self.lock:
                accepted = (
                    identity in self.allowed_ids and identity not in self.sessions
                )
                if accepted:
                    self.sessions[identity] = sock
            self._send(sock, "register_ack", identity, {"accepted": accepted})
            if not accepted:
                logger.warning(
                    "Registration rejected: %s (unknown or duplicate ID)", identity
                )
                return
            logger.info("Agent registered: %s", identity)
            deadline = time.monotonic() + self.config.heartbeat_timeout
            while not self.stop_event.is_set():
                value = recv_message(sock, deadline, self.config.max_message_size)
                require(value["agent_id"] == identity, detail="Agent ID changed")
                kind = value["type"]
                if kind == "heartbeat":
                    deadline = time.monotonic() + self.config.heartbeat_timeout
                    self._send(sock, "heartbeat_ack", identity)
                    with self.lock:
                        self.heartbeats += 1
                    logger.debug("Heartbeat: %s", identity)
                elif kind == "metrics":
                    with self.lock:
                        self.received += 1
                    logger.debug(
                        "Snapshot received: %s %s",
                        identity,
                        value["payload"]["timestamp"],
                    )
                    self.on_metrics(value)
                elif kind == "disconnect":
                    break
                else:
                    raise ProtocolError(
                        "unexpected_message", "Unexpected message after registration"
                    )
        except ProtocolError as exc:
            with self.lock:
                self.protocol_errors += 1
            logger.warning("Protocol error: %s %s", exc.code, exc)
            with suppress(OSError, ValueError):
                self._send(
                    sock,
                    "error",
                    identity or "unknown",
                    {"code": exc.code, "message": str(exc)},
                )
        except (OSError, EOFError) as exc:
            logger.debug("Connection ended: %s %s", identity, exc)
        except Exception:
            logger.exception("Session callback failed: %s", identity)
        finally:
            close_socket(sock)
            with self.lock:
                if self.sessions.get(identity) is sock:
                    del self.sessions[identity]
                self.workers.pop(sock, None)
            logger.info("Agent disconnected: %s", identity)

    def stop(self):
        self.stop_event.set()
        close_socket(self.listener)
        self.thread.join(2)
        with self.lock:
            workers = list(self.workers.items())
        for sock, _ in workers:
            close_socket(sock)
        deadline = time.monotonic() + 3
        for _, thread in workers:
            thread.join(max(0, deadline - time.monotonic()))
        logger.info("Server shutdown")
