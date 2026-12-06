import json
import socket
import struct
import threading
import time

import pytest

from network_monitor.common.protocol import (
    ProtocolError,
    decode_message,
    encode_message,
    message,
    recv_message,
    send_message,
)


def test_utf8_roundtrip_and_frames():
    value = message(
        "register",
        "id",
        {"agent_name": "Máy chủ", "hostname": "host", "schema_version": 1},
    )
    data = encode_message(value)
    assert b"\\u" not in data
    assert decode_message(data) == value
    left, right = socket.socketpair()
    with left, right:
        frame = struct.pack("!I", len(data)) + data

        def writer():
            for byte in frame:
                left.sendall(bytes([byte]))
            send_message(left, value)

        worker = threading.Thread(target=writer)
        worker.start()
        assert recv_message(right, time.monotonic() + 2) == value
        assert recv_message(right, time.monotonic() + 2) == value
        worker.join()


@pytest.mark.parametrize(
    "data",
    [
        b"[]",
        b"null",
        b"1",
        b"{}",
        b"{",
        b"\xff",
        b'{"x":NaN}',
        b'{"x":Infinity}',
        b'{"x":-Infinity}',
        b'{"x":1e999}',
        b"[" * 2000,
    ],
)
def test_invalid_json(data):
    with pytest.raises(ProtocolError):
        decode_message(data)


@pytest.mark.parametrize(
    "key,value",
    [
        ("type", "command"),
        ("type", []),
        ("agent_id", ""),
        ("agent_id", 1),
        ("timestamp", "bad"),
        ("timestamp", None),
        ("timestamp", "2026-01-01"),
        ("timestamp", "2026-01-01T00:00:00+01:00"),
        ("protocol_version", 2),
        ("protocol_version", True),
        ("payload", []),
        ("payload", {"x": 1}),
    ],
)
def test_invalid_envelope(key, value):
    data = message("heartbeat", "id")
    data[key] = value
    with pytest.raises(ProtocolError):
        decode_message(json.dumps(data).encode())


@pytest.mark.parametrize(
    "key", ["type", "agent_id", "timestamp", "protocol_version", "payload"]
)
def test_missing(key):
    data = message("heartbeat", "id")
    del data[key]
    with pytest.raises(ProtocolError):
        encode_message(data)


@pytest.mark.parametrize("length", [0, 16777217, 4294967295])
def test_bad_length(length):
    left, right = socket.socketpair()
    with left, right:
        left.sendall(struct.pack("!I", length))
        with pytest.raises(ProtocolError):
            recv_message(right, time.monotonic() + 1)


@pytest.mark.parametrize("data", [b"", b"\0", struct.pack("!I", 20) + b"{}"])
@pytest.mark.parametrize("eof", [True, False])
def test_partial_failure(data, eof):
    left, right = socket.socketpair()
    with left, right:
        left.sendall(data)
        if eof:
            left.shutdown(socket.SHUT_WR)
        with pytest.raises(EOFError if eof else TimeoutError):
            recv_message(right, time.monotonic() + 0.02)


def test_encode_limit_and_nonfinite():
    with pytest.raises(ProtocolError):
        encode_message(message("heartbeat", "id"), 1)
    value = message("register_ack", "id", {"accepted": True, "extra": float("nan")})
    with pytest.raises(ProtocolError):
        encode_message(value)


@pytest.mark.parametrize(
    "key,value",
    [
        ("cpu", None),
        ("memory", []),
        ("processes", {"items": []}),
        ("agent_id", "other"),
        ("schema_version", 2),
        ("schema_version", True),
    ],
)
def test_invalid_snapshot_schema(key, value):
    from network_monitor.common.models import SystemMetricsSnapshot

    snapshot = SystemMetricsSnapshot("id", "name", "2026-12-06T00:00:00Z").to_dict()
    snapshot[key] = value
    with pytest.raises(ProtocolError):
        message("metrics", "id", snapshot)


def test_nested_snapshot_field_type():
    from network_monitor.common.models import SystemMetricsSnapshot

    snapshot = SystemMetricsSnapshot("id", "name", "2026-12-06T00:00:00Z").to_dict()
    snapshot["processes"]["items"] = [{"pid": True}]
    with pytest.raises(ProtocolError):
        message("metrics", "id", snapshot)
    snapshot["processes"]["items"] = None
    snapshot["cpu"]["usage_percent"] = "high"
    with pytest.raises(ProtocolError):
        message("metrics", "id", snapshot)
