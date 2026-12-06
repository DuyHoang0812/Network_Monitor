"""Protocol v1. All receive deadlines are local monotonic absolute times."""

import json
import math
import select
import socket
import struct
import time
from contextlib import suppress
from datetime import UTC, datetime
from enum import StrEnum

MAX_MESSAGE_SIZE = 16 * 1024 * 1024


class ProtocolError(ValueError):
    def __init__(self, code, detail):
        self.code = code
        super().__init__(detail)


class MessageType(StrEnum):
    REGISTER = "register"
    REGISTER_ACK = "register_ack"
    METRICS = "metrics"
    HEARTBEAT = "heartbeat"
    HEARTBEAT_ACK = "heartbeat_ack"
    DISCONNECT = "disconnect"
    ERROR = "error"


def require(condition, code="invalid_message", detail="Invalid message"):
    if not condition:
        raise ProtocolError(code, detail)


def utc_timestamp(value):
    require(isinstance(value, str))
    try:
        parsed = datetime.fromisoformat(value)
        require(
            parsed.utcoffset() is not None and parsed.utcoffset().total_seconds() == 0
        )
    except ValueError as exc:
        raise ProtocolError("invalid_message", "Invalid UTC timestamp") from exc


def validate(message):
    require(isinstance(message, dict))
    require(
        {"protocol_version", "type", "agent_id", "timestamp", "payload"}
        <= message.keys()
    )
    require(
        type(message["protocol_version"]) is int and message["protocol_version"] == 1,
        "unsupported_protocol",
        "Unsupported protocol version",
    )
    require(
        isinstance(message["type"], str)
        and message["type"] in {m.value for m in MessageType}
    )
    require(isinstance(message["agent_id"], str) and bool(message["agent_id"].strip()))
    utc_timestamp(message["timestamp"])
    p = message["payload"]
    require(isinstance(p, dict))
    kind = message["type"]
    if kind in ("register", "metrics"):
        require(
            type(p.get("schema_version")) is int and p["schema_version"] == 1,
            "unsupported_schema",
            "Unsupported snapshot schema",
        )
        require(isinstance(p.get("agent_name"), str) and bool(p["agent_name"].strip()))
    if kind == "register":
        require(isinstance(p.get("hostname"), str) and bool(p["hostname"].strip()))
    elif kind == "register_ack":
        require(type(p.get("accepted")) is bool)
    elif kind == "metrics":
        require(p.get("agent_id") == message["agent_id"])
        utc_timestamp(p.get("timestamp"))
        for key in (
            "system",
            "cpu",
            "memory",
            "disk",
            "network",
            "processes",
            "collection_errors",
        ):
            require(isinstance(p.get(key), dict))
        # All schema fields must be present, including nullable collector values.
        from network_monitor.common.models import SystemMetricsSnapshot

        validate_model(SystemMetricsSnapshot, p)
    elif kind == "error":
        require(all(isinstance(p.get(k), str) and p[k] for k in ("code", "message")))
    elif kind in ("heartbeat", "heartbeat_ack", "disconnect"):
        require(not p)
    return message


def validate_model(model, value):
    """Validate existing dataclass annotations without changing schema or values."""
    import types
    from dataclasses import is_dataclass
    from typing import get_args, get_origin, get_type_hints

    def matches(annotation, item):
        origin, args = get_origin(annotation), get_args(annotation)
        if origin is types.UnionType:
            return any(matches(option, item) for option in args)
        if is_dataclass(annotation):
            if not isinstance(item, dict):
                return False
            return all(
                key in item and matches(kind, item[key])
                for key, kind in get_type_hints(annotation).items()
            )
        if origin is list:
            return isinstance(item, list) and all(
                matches(args[0], child) for child in item
            )
        if origin is dict:
            return isinstance(item, dict) and all(
                matches(args[0], key) and matches(args[1], child)
                for key, child in item.items()
            )
        if annotation is float:
            return type(item) in (int, float)
        return type(item) is annotation

    require(matches(model, value), detail="Invalid snapshot schema fields")


def message(kind, agent_id, payload=None):
    return validate(
        {
            "protocol_version": 1,
            "type": str(kind),
            "agent_id": agent_id,
            "timestamp": datetime.now(UTC).isoformat(),
            "payload": payload or {},
        }
    )


def encode_message(value, maximum=MAX_MESSAGE_SIZE):
    validate(value)
    try:
        data = json.dumps(
            value, ensure_ascii=False, allow_nan=False, separators=(",", ":")
        ).encode("utf-8")
    except (ValueError, TypeError, UnicodeError, RecursionError) as exc:
        raise ProtocolError("invalid_json", "Cannot encode JSON") from exc
    require(0 < len(data) <= maximum, "message_too_large", "Payload exceeds limit")
    return data


def decode_message(data):
    def constant(value):
        raise ValueError("Non-finite JSON")

    def floating(value):
        number = float(value)
        if not math.isfinite(number):
            raise ValueError("Non-finite JSON")
        return number

    try:
        value = json.loads(
            data.decode("utf-8"), parse_constant=constant, parse_float=floating
        )
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise ProtocolError("invalid_json", "Invalid UTF-8 or JSON") from exc
    return validate(value)


def send_message(sock, value, maximum=MAX_MESSAGE_SIZE):
    data = encode_message(value, maximum)
    sock.sendall(struct.pack("!I", len(data)) + data)
    return len(data) + 4


def recv_exact(sock, count, deadline):
    data = bytearray()
    while len(data) < count:
        remaining = deadline - time.monotonic()
        if remaining <= 0 or not select.select([sock], [], [], max(0, remaining))[0]:
            raise TimeoutError("Frame deadline expired; connection must close")
        chunk = sock.recv(min(count - len(data), 65536))
        if not chunk:
            raise EOFError("Connection closed during frame")
        data.extend(chunk)
    return bytes(data)


def recv_message(sock, deadline, maximum=MAX_MESSAGE_SIZE):
    length = struct.unpack("!I", recv_exact(sock, 4, deadline))[0]
    require(0 < length <= maximum, "invalid_frame", "Invalid frame length")
    return decode_message(recv_exact(sock, length, deadline))


def close_socket(sock):
    with suppress(OSError):
        sock.shutdown(socket.SHUT_RDWR)
    sock.close()
