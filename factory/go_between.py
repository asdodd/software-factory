"""The supervisor's way for factory.tool to reach the ticket and code tools without giving an agent a token.

The supervisor listens on a Unix socket that only its user can open. An agent's factory.tool sends it the
command and the text of --file. The command runs as a new factory.tool with the supervisor's settings and
tokens, so it can do what factory.tool does and nothing more: no merge, no approval, no closed ticket. It
never opens a file the agent names, and no token is in what comes back.
"""

import hashlib
import json
import os
import socket
import socketserver
import subprocess
import sys
import threading
from collections.abc import Iterable
from contextlib import suppress
from pathlib import Path

from factory.version import KIT

NAME = "tool.sock"
LONGEST = 100
FALLBACK = "~/.config/software-factory"
LIMIT = 2_000_000
SEND_SECONDS = 30
RUN_SECONDS = 300
HIDDEN = "[token]"


def address(cfg: dict, config: str | Path) -> Path:
    """The socket of the factory with these settings. A Mac takes only a short path for one, so a long
    one is replaced by a name made from it."""
    return short(Path(config).resolve().parent / cfg["supervisor"]["control_dir"] / NAME)


def short(path: Path) -> Path:
    """The socket's path, or the name that stands for one that is too long."""
    if len(os.fsencode(path)) <= LONGEST:
        return path
    return Path(FALLBACK).expanduser() / f"{hashlib.sha256(os.fsencode(path)).hexdigest()[:12]}.sock"


def _read(line: socket.socket) -> bytes:
    got = bytearray()
    while chunk := line.recv(65536):
        got += chunk
        if len(got) > LIMIT:
            raise ValueError("too long")
    return bytes(got)


def ask(path: Path, argv: list[str], text: str | None) -> tuple[int, str, str] | None:
    """The exit code, output and errors of the command, or None when nothing listens."""
    with socket.socket(socket.AF_UNIX) as line:
        try:
            line.connect(str(path))
        except OSError:
            return None
        line.settimeout(RUN_SECONDS + SEND_SECONDS)
        try:
            line.sendall(json.dumps({"argv": argv, "text": text}).encode())
            line.shutdown(socket.SHUT_WR)
            answer = json.loads(_read(line))
        except (OSError, ValueError) as e:
            return 1, "", f"the supervisor gave no answer ({type(e).__name__}). The command may have run.\n"
    return answer["code"], answer["out"], answer["err"]


def _hide(said: str, secrets: Iterable[str]) -> str:
    for secret in secrets:
        said = said.replace(secret, HIDDEN)
    return said


class Server(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True

    def __init__(self, path: Path, config: str, token_names: Iterable[str]):
        self.config = str(Path(config).resolve())
        self.token_names = tuple(token_names)
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.unlink(missing_ok=True)
        super().__init__(str(path), _Call)
        os.chmod(path, 0o600)
        threading.Thread(target=self.serve_forever, daemon=True).start()

    def run(self, request: bytes) -> tuple[int, str, str]:
        done = subprocess.run(
            [sys.executable, "-B", "-m", "factory.tool", "--config", self.config, "--relayed"],
            input=request,
            cwd=KIT,
            capture_output=True,
            timeout=RUN_SECONDS,
        )
        secrets = [os.environ[name] for name in self.token_names if os.environ.get(name)]
        out, err = (_hide(said.decode(errors="replace"), secrets) for said in (done.stdout, done.stderr))
        return done.returncode, out, err

    def close(self) -> None:
        self.shutdown()
        self.server_close()
        self.path.unlink(missing_ok=True)


class _Call(socketserver.BaseRequestHandler):
    server: Server

    def handle(self) -> None:
        self.request.settimeout(SEND_SECONDS)
        try:
            code, out, err = self.server.run(_read(self.request))
        except (OSError, ValueError, subprocess.TimeoutExpired) as e:
            code, out, err = 1, "", f"the supervisor couldn't run that ({type(e).__name__})\n"
        with suppress(OSError):
            self.request.sendall(json.dumps({"code": code, "out": out, "err": err}).encode())
