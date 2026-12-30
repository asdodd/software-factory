"""One request and one JSON answer over a Unix socket that only its user can open."""

import json
import os
import socket
import socketserver
import threading
from collections.abc import Callable
from contextlib import suppress
from functools import partial
from pathlib import Path
from typing import Any

SEND_SECONDS = 30


def _read(line: socket.socket, limit: int) -> bytes:
    got = bytearray()
    while chunk := line.recv(65536):
        got += chunk
        if len(got) > limit:
            raise ValueError("too long")
    return bytes(got)


def connect(path: Path) -> socket.socket | None:
    """None when nothing listens there."""
    line = socket.socket(socket.AF_UNIX)
    try:
        line.connect(str(path))
    except OSError:
        line.close()
        return None
    return line


def exchange(line: socket.socket, request: bytes, seconds: float, limit: int) -> Any:
    """The answer to the request. Raises OSError or ValueError when none comes."""
    line.settimeout(seconds)
    line.sendall(request)
    line.shutdown(socket.SHUT_WR)
    return json.loads(_read(line, limit))


class Server(socketserver.ThreadingUnixStreamServer):
    """A subclass says what to answer in `reply`, which reads the request by calling what it is given."""

    daemon_threads = True
    limit: int

    def __init__(self, path: Path):
        self.path = path
        path.unlink(missing_ok=True)
        super().__init__(str(path), _Call)
        os.chmod(path, 0o600)
        threading.Thread(target=self.serve_forever, daemon=True).start()

    def reply(self, request: Callable[[], bytes]) -> object:
        raise NotImplementedError

    def close(self) -> None:
        self.shutdown()
        self.server_close()
        self.path.unlink(missing_ok=True)


class _Call(socketserver.BaseRequestHandler):
    server: Server

    def handle(self) -> None:
        self.request.settimeout(SEND_SECONDS)
        answer = self.server.reply(partial(_read, self.request, self.server.limit))
        with suppress(OSError):
            self.request.sendall(json.dumps(answer).encode())
