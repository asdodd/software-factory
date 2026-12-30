"""The socket between the process that holds pasted keys (factory.key_holder) and the ones that need what a
check or a log query finds with them.

Only requests and answers cross it. No answer holds a value.
"""

import json
import os
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path

from factory import unix_socket
from factory.go_between import LONGEST, short
from factory.store import environment_keys_dir

LIMIT = 4_000_000
ANSWER_SECONDS = 600


def address(control: str | Path) -> Path:
    """A home folder can be too long for a socket as well, such as the practice board's, so /tmp is the last one."""
    path = short(environment_keys_dir(control).resolve() / "keys.sock")
    if len(os.fsencode(path)) <= LONGEST:
        return path
    return Path("/tmp") / f"software-factory-{os.getuid()}" / path.name


def _mine(folder: Path) -> bool:
    """Whether no other person could have put a socket there."""
    return folder.stat().st_uid == os.getuid()


def ask(control: str | Path, request: dict) -> dict | None:
    """The holder's answer, or None when nothing holds keys here."""
    path = address(control)
    try:
        line = unix_socket.connect(path) if _mine(path.parent) else None
        if line is None:
            return None
        with line:
            return unix_socket.exchange(line, json.dumps(request).encode(), ANSWER_SECONDS, LIMIT)
    except (OSError, ValueError):
        return None


class Server(unix_socket.Server):
    limit = LIMIT

    def __init__(self, path: Path, handle: Callable[[dict], dict]):
        self.answer = handle
        self.made = [folder for folder in (path.parent, *path.parent.parents) if not folder.exists()]
        try:
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            if not _mine(path.parent):
                raise PermissionError(f"{path.parent} is another person's")
            super().__init__(path)
        except OSError:
            self._remove_made()
            raise

    def reply(self, request: Callable[[], bytes]) -> object:
        try:
            return self.answer(json.loads(request()))
        except (Exception, SystemExit) as e:
            return {"error": type(e).__name__}

    def _remove_made(self) -> None:
        for folder in self.made:
            with suppress(OSError):
                folder.rmdir()

    def close(self) -> None:
        super().close()
        self._remove_made()


def _answering(path: Path) -> bool:
    line = unix_socket.connect(path)
    if line is None:
        return False
    line.close()
    return True


def serve(control: str | Path, handle: Callable[[dict], dict]) -> Server | None:
    """None when another process answers there already, or the socket can't be made."""
    path = address(control)
    if _answering(path):
        return None
    try:
        return Server(path, handle)
    except OSError:
        return None
