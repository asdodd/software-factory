"""Run a command with pasted keys that other programs of the same user can't read back.

A process's environment, arguments and files can be read by any program of the same user, and what an agent reads
goes to its model provider. So `aws` is given its keys as the answer to its `credential_process`, over a socket
that answers only a child of that very `aws`, once. That child hands the answer to `aws` through a pipe, as a
`credential_process` has to, and Linux lets another program of the user open a pipe through /proc. A command of
one's own reads them on its standard input, which is a socket, so it can't be opened that way.
"""

import json
import os
import shlex
import socket
import struct
import subprocess
import sys
import tempfile
import threading
from collections.abc import Callable, Mapping
from contextlib import suppress
from pathlib import Path

from factory import env_keys

HELPER = (
    "import socket,sys;s=socket.socket(socket.AF_UNIX);s.connect(sys.argv[1]);"
    'sys.stdout.buffer.write(s.makefile("rb").read())'
)
NOWHERE = "/nonexistent"
"""The home folder of an `aws` with pasted keys, so that no file of the person's can add code or an address."""
DROPPED = (
    *env_keys.CREDENTIALS,
    "AWS_PROFILE",
    "AWS_DEFAULT_PROFILE",
    "AWS_ROLE_ARN",
    "AWS_WEB_IDENTITY_TOKEN_FILE",
    "PYTHONPATH",
    "PYTHONHOME",
    "PYTHONSTARTUP",
)
DEEPEST = 10


def _peer(line: socket.socket) -> int:
    """The process at the other end."""
    if sys.platform == "darwin":
        return line.getsockopt(0, 2)
    return struct.unpack("3i", line.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))[0]


def _descends(pid: int, root: int) -> bool:
    for _ in range(DEEPEST):
        said = subprocess.run(["ps", "-o", "ppid=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
        if not said.isdigit() or int(said) <= 1:
            return False
        pid = int(said)
        if pid == root:
            return True
    return False


def _stamp(*paths: Path) -> list[tuple[int, int]]:
    """Changes when a file is written, replaced or moved, and no program of the user can set it back."""
    found = [path.stat() for path in paths]
    return [(one.st_ino, one.st_ctime_ns) for one in found]


def _answer(server: socket.socket, running: subprocess.Popen, answer: bytes, untouched: Callable[[], bool]) -> None:
    server.settimeout(0.05)
    given = False
    while running.poll() is None:
        try:
            line, _ = server.accept()
        except TimeoutError:
            continue
        except OSError:
            return
        with line, suppress(OSError):
            line.settimeout(5)
            if not given and _descends(_peer(line), running.pid) and untouched():
                line.sendall(answer)
                given = True


def _finish(running: subprocess.Popen, timeout: float) -> subprocess.CompletedProcess:
    try:
        out, err = running.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        running.kill()
        running.communicate()
        raise
    return subprocess.CompletedProcess(running.args, running.returncode, out, err)


def aws(command: list[str], keys: Mapping[str, str], timeout: float) -> subprocess.CompletedProcess:
    """Run `aws` so that it signs in with the pasted keys. No value is in its environment, arguments or files."""
    token = keys.get("AWS_SESSION_TOKEN") or keys.get("AWS_SECURITY_TOKEN")
    said = {"Version": 1, "AccessKeyId": keys["AWS_ACCESS_KEY_ID"]}
    said["SecretAccessKey"] = keys.get("AWS_SECRET_ACCESS_KEY", "")
    if token:
        said["SessionToken"] = token
    with tempfile.TemporaryDirectory(prefix="sf-", dir="/tmp") as made:
        folder = Path(made)
        address, config = folder / "s", folder / "config"
        helper = shlex.join([sys.executable, "-I", "-S", "-c", HELPER, str(address)])
        config.write_text(f"[default]\ncredential_process = {helper}\n")
        environment = {name: value for name, value in os.environ.items() if name not in DROPPED}
        environment.update({name: value for name, value in keys.items() if name in env_keys.PLAIN})
        environment.pop("AWS_CREDENTIAL_EXPIRATION", None)
        environment.update(
            AWS_CONFIG_FILE=str(config),
            AWS_SHARED_CREDENTIALS_FILE=os.devnull,
            AWS_EC2_METADATA_DISABLED="true",
            PYTHONNOUSERSITE="1",
            HOME=NOWHERE,
        )
        with socket.socket(socket.AF_UNIX) as server:
            server.bind(str(address))
            server.listen()
            before = _stamp(folder, config)
            running = subprocess.Popen(
                command,
                env=environment,
                text=True,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            answering = threading.Thread(
                target=_answer,
                args=(server, running, json.dumps(said).encode(), lambda: _stamp(folder, config) == before),
            )
            answering.start()
            try:
                return _finish(running, timeout)
            finally:
                answering.join()


def on_stdin(command: list[str], keys: Mapping[str, str], timeout: float) -> subprocess.CompletedProcess:
    """Run a command that reads `NAME=value` lines on its standard input."""
    mine, theirs = socket.socketpair()
    lines = "".join(f"{name}={value}\n" for name, value in keys.items()).encode()

    def send() -> None:
        with suppress(OSError):
            mine.sendall(lines)
            mine.shutdown(socket.SHUT_WR)

    with mine, theirs:
        running = subprocess.Popen(
            command,
            env={name: value for name, value in os.environ.items() if name not in keys},
            text=True,
            stdin=theirs.fileno(),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        theirs.close()
        sending = threading.Thread(target=send)
        sending.start()
        try:
            return _finish(running, timeout)
        finally:
            mine.close()
            sending.join()
