import sys
import socket
import threading
import json
import tomllib

import psutil
import textual


def test_python_version():
    assert sys.version_info >= (3, 12)


def test_psutil():
    assert psutil.cpu_count() > 0
    assert psutil.virtual_memory().total > 0


def test_textual():
    assert textual is not None


def test_socket():
    with socket.socket(
        socket.AF_INET,
        socket.SOCK_STREAM
    ) as sock:
        assert sock.fileno() >= 0


def test_threading():
    assert threading.active_count() >= 1


def test_json():
    data = {"status": "online"}
    assert json.loads(json.dumps(data)) == data


def test_toml():
    config = tomllib.loads("port = 9000")
    assert config["port"] == 9000