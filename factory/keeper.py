"""The socket between the process that holds pasted keys (factory.key_holder) and the ones that need what a
check or a log query finds with them.

Only requests and answers cross it. No answer holds a value.
"""

import json
import os
import socket
import socketserver
import threading
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path

from factory.go_between import LONGEST, short
from factory.store import environment_keys_dir

LIMIT = 4_000_000
SEND_SECONDS, ANSWER_SECONDS = 30, 600


def address(control: str | Path) -> Path:
    """A home folder can be too long for a socket as well, such as the practice board's, so /tmp is the last one."""
    path = short(environment_keys_dir(control).resolve() / "keys.sock")
    if len(os.fsencode(path)) <= LONGEST:
        return path
    return Path("/tmp") / f"software-factory-{os.getuid()}" / path.name


def _mine(folder: Path) -> bool:
    """Whether no other person could have put a socket there."""
    return folder.stat().st_uid == os.getuid()


def _read(line: socket.socket) -> dict:
    got = bytearray()
    while chunk := line.recv(65536):
        got += chunk
        if len(got) > LIMIT:
            raise ValueError("too long")
    return json.loads(got)


def ask(control: str | Path, request: dict) -> dict | None:
    """The holder's answer, or None when nothing holds keys here."""
    with socket.socket(socket.AF_UNIX) as line:
        try:
            path = address(control)
            if not _mine(path.parent):
                return None
            line.connect(str(path))
            line.settimeout(ANSWER_SECONDS)
            line.sendall(json.dumps(request).encode())
            line.shutdown(socket.SHUT_WR)
            return _read(line)
        except (OSError, ValueError):
            return None


def _answering(path: Path) -> bool:
    with socket.socket(socket.AF_UNIX) as line:
        try:
            line.connect(str(path))
        except OSError:
            return False
        return True


class Server(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True

    def __init__(self, path: Path, handle: Callable[[dict], dict]):
        self.path, self.answer = path, handle
        self.made = [folder for folder in (path.parent, *path.parent.parents) if not folder.exists()]
        try:
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            if not _mine(path.parent):
                raise PermissionError(f"{path.parent} is another person's")
            path.unlink(missing_ok=True)
            super().__init__(str(path), _Call)
        except OSError:
            self._remove_made()
            raise
        os.chmod(path, 0o600)
        threading.Thread(target=self.serve_forever, daemon=True).start()

    def _remove_made(self) -> None:
        for folder in self.made:
            with suppress(OSError):
                folder.rmdir()

    def close(self) -> None:
        self.shutdown()
        self.server_close()
        self.path.unlink(missing_ok=True)
        self._remove_made()


class _Call(socketserver.BaseRequestHandler):
    server: Server

    def handle(self) -> None:
        self.request.settimeout(SEND_SECONDS)
        try:
            answer = self.server.answer(_read(self.request))
        except (Exception, SystemExit) as e:
            answer = {"error": type(e).__name__}
        with suppress(OSError):
            self.request.sendall(json.dumps(answer).encode())


def serve(control: str | Path, handle: Callable[[dict], dict]) -> Server | None:
    """None when another process answers there already, or the socket can't be made."""
    path = address(control)
    if _answering(path):
        return None
    try:
        return Server(path, handle)
    except OSError:
        return None
