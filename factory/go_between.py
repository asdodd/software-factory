"""The supervisor's way for factory.tool to reach the ticket and code tools without giving an agent a token.

The supervisor listens on a Unix socket that only its user can open. An agent's factory.tool sends it the
command and the text of --file. The command runs as a new factory.tool with the supervisor's settings and
tokens, so it can do what factory.tool does and nothing more: no merge, no approval, no closed ticket. It
never opens a file the agent names, and no token is in what comes back.
"""

import hashlib
import json
import os
import subprocess
import sys
from collections.abc import Callable, Iterable
from pathlib import Path

from factory import unix_socket
from factory.version import KIT

NAME = "tool.sock"
LONGEST = 100
FALLBACK = "~/.config/software-factory"
LIMIT = 2_000_000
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


def ask(path: Path, argv: list[str], text: str | None) -> tuple[int, str, str] | None:
    """The exit code, output and errors of the command, or None when nothing listens."""
    line = unix_socket.connect(path)
    if line is None:
        return None
    with line:
        request = json.dumps({"argv": argv, "text": text}).encode()
        try:
            answer = unix_socket.exchange(line, request, RUN_SECONDS + unix_socket.SEND_SECONDS, LIMIT)
        except (OSError, ValueError) as e:
            return 1, "", f"the supervisor gave no answer ({type(e).__name__}). The command may have run.\n"
    return answer["code"], answer["out"], answer["err"]


def _hide(said: str, secrets: Iterable[str]) -> str:
    for secret in secrets:
        said = said.replace(secret, HIDDEN)
    return said


class Server(unix_socket.Server):
    limit = LIMIT

    def __init__(self, path: Path, config: str, token_names: Iterable[str]):
        self.config = str(Path(config).resolve())
        self.token_names = tuple(token_names)
        path.parent.mkdir(parents=True, exist_ok=True)
        super().__init__(path)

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

    def reply(self, request: Callable[[], bytes]) -> object:
        try:
            code, out, err = self.run(request())
        except (OSError, ValueError, subprocess.TimeoutExpired) as e:
            code, out, err = 1, "", f"the supervisor couldn't run that ({type(e).__name__})\n"
        return {"code": code, "out": out, "err": err}
