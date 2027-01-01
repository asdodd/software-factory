"""What a person can tell the board, in the terminal or on the served page.

The terminal has one line for everything. The page has a box on each ticket, and
one bar for what covers all of them. Each line becomes one supervisor command, so the board can do nothing that
`factory.supervisor` would refuse. The page is served to this machine only, and
only to someone who has the link, which holds a new random token each time.
"""

import hmac
import json
import os
import re
import secrets
import select
import subprocess
import sys
import termios
import tty
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager, suppress
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import parse_qs

from factory import environment_edit
from factory.local_server import LocalServer
from factory.terminal import Terminals
from factory.tracker import KEY

KIT = Path(__file__).parent.parent
RELEASE = "release claim"
CALLS = ("takeback", "handoff", "halt", "resume", "cleaned", "cleanup")
TICKET_HELP = "Type a message for the agent, or takeback, handoff, halt, resume or release claim"
GLOBAL_HELP = "This only takes claim, and halt and resume for everything. Click a ticket to act on that one."
HELP = (
    "Type: <KEY> <message>, claim <KEY>, release <KEY>, takeback <KEY>, handoff <KEY>, cleanup <KEY>, cleaned <KEY>, "
    "halt [<KEY>] or resume [<KEY>]"
)
TIMEOUT_SECONDS = 300
MAX_BODY = 1024 * 1024
ENVIRONMENTS = ("environments-set", "environments-check")
KEYS = "environment-keys "
"""A paste of keys. The board takes it itself, so that no value becomes a program's argument."""
LOCAL = ("127.0.0.1", "localhost")
WEB = Path(__file__).resolve().parent / "web"
SCRIPTS = {f"web/{name}": name for name in ("mermaid.min.js", "xterm.js", "xterm-addon-fit.js")}
PRACTICE = ("practice", "practice start", "practice stop")
OUTSIDE_CHECKS = ("command", "web")
TOOL_SETTINGS = ("code.kind", "code.url", "tickets.kind", "tickets.url")
WORKED = {"halt": "halt:", "resume": "halt:", "claim": "claimed ", "release": "released "}
ESCAPES = re.compile(r"\x1b(\[[0-?]*[ -/]*[@-~]|O.|.)?")


def parse(line: str) -> list[str] | None:
    """The supervisor's arguments for a typed line, or None if it isn't a command."""
    first, _, rest = line.strip().partition(" ")
    rest = rest.strip()
    if first == "repos-in" and rest and len(rest.split()) == 1 and not rest.startswith("-"):
        return [first, rest]
    if first in (
        "recur",
        "new",
        "plan",
        "settings",
        "settings-check",
        "settings-idle",
        "setup-chat",
        "repos-add",
        "setup-look",
        "todo",
        "suggest",
        "ops",
        "teach",
        "seen",
        *ENVIRONMENTS,
    ):
        try:
            request = json.loads(rest)
        except ValueError:
            return None
        return [first, rest] if isinstance(request, dict) else None
    if first in ("halt", "resume"):
        if not rest:
            return [first]
        return [first, "--ticket", rest] if KEY.fullmatch(rest) else None
    if first == "overnight" and re.fullmatch(r"off|\d\d:\d\d", rest):
        return [first, rest]
    if line.strip() in ("environments", "models"):
        return [first]
    if first == "features" and re.fullmatch(r"[a-z_]+(,[a-z_]+)*", rest):
        return [first, rest]
    if first == "ready" and rest in ("", "--now"):
        return line.split()
    if first in ("takeback", "handoff", "cleaned", "cleanup", "claim", "release", "lineup", "leaveline", "investigate"):
        if not KEY.fullmatch(rest):
            return None
        return [first, rest, "--confirmed"] if first == "handoff" else [first, rest]
    return ["prompt", "--", first, rest] if KEY.fullmatch(first) and rest else None


def _payload(line: str) -> tuple[str, object]:
    first, _, rest = line.partition(" ")
    try:
        return first, json.loads(rest)
    except ValueError:
        return first, None


def made_up_tools(line: str) -> str:
    """A check of settings without the code and ticket tools, which the practice board never asks about."""
    first, given = _payload(line)
    if first != "settings-check" or not isinstance(given, dict):
        return line
    return f"{first} {json.dumps({name: value for name, value in given.items() if name not in TOOL_SETTINGS})}"


def reaches_outside(line: str) -> bool:
    """Whether a typed line changes a tool, or asks for a check that runs a program or calls a typed address."""
    first, given = _payload(line)
    if first == "settings":
        return isinstance(given, dict) and any(name in TOOL_SETTINGS for name in given)
    if first not in ENVIRONMENTS:
        return False

    def kinds(value: object) -> bool:
        if isinstance(value, dict):
            return value.get("kind") in OUTSIDE_CHECKS or any(map(kinds, value.values()))
        return isinstance(value, list) and any(map(kinds, value))

    return kinds(given)


def parse_for(key: str, line: str) -> list[str] | None:
    """The supervisor's arguments for a line typed on one ticket: a call by itself, or else a message."""
    if not KEY.fullmatch(key) or not line:
        return None
    call = line.lower()
    if call == RELEASE:
        return ["release", key]
    return parse(f"{call} {key}") if call in CALLS else ["prompt", "--", key, line]


def _answer(command: list[str]) -> str:
    key = command[-1] if len(command) > 1 else ""
    if command[0] == "claim":
        return f"Claimed {key}. Its agent starts when there is room."
    if command[0] == "halt":
        return f"Halted {key or 'all tickets'}. The factory keeps {'the ticket' if key else 'them'}."
    return f"Resumed {key}." if key else "Resumed. A ticket or repo halted on its own stays halted."


def run(config: str, line: str) -> str:
    """Do what a line typed in the terminal asks, and say what happened."""
    command = parse(line)
    return HELP if command is None else execute(config, command)[1]


def take_keys(config: str, asked: str) -> tuple[bool, str]:
    """(whether it was done, what happened). An unforeseen error says only its kind, never what was pasted."""
    try:
        return True, environment_edit.keys(config, asked)
    except SystemExit as e:
        return False, f"Not done: {e}"
    except Exception as e:
        return False, f"Not done: {type(e).__name__}"


def change_environments(config: str, command: list[str]) -> tuple[bool, str]:
    """A change or a check of an environment, made in this process, whose memory holds the pasted keys."""
    act = environment_edit.command if command[0] == "environments-set" else environment_edit.check
    try:
        return True, act(config, command[1])
    except SystemExit as e:
        return False, f"Not done: {e}"
    except Exception as e:
        return False, f"Not done: {type(e).__name__}"


def execute(config: str, command: list[str]) -> tuple[bool, str]:
    """(whether it was done, what happened)"""
    if command[0] in ENVIRONMENTS:
        return change_environments(config, command)
    try:
        done = subprocess.run(
            [sys.executable, "-B", "-m", "factory.supervisor", "--config", config, *command],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=TIMEOUT_SECONDS,
            stdin=subprocess.DEVNULL,
            env={**os.environ, "PYTHONPATH": str(KIT)},
        )
    except OSError as e:
        return False, f"Not done: {e.strerror}"
    except subprocess.TimeoutExpired:
        return False, f"No answer after {TIMEOUT_SECONDS} seconds. Check with `factory.supervisor status`."
    said = " ".join((done.stdout + done.stderr).split())
    if command[0] in WORKED and done.stdout.startswith(WORKED[command[0]]):
        about = f" {command[1]}: " if command[0] in ("claim", "release") else ""
        problems = " ".join(line.strip() for line in done.stderr.splitlines() if about in line)
        if command[0] == "release":
            return True, (
                f"Released {command[1]}. But its ticket still has to be told, so the factory keeps trying: "
                f"{problems[-500:]}"
                if problems
                else f"Released {command[1]}. Its ai-claimed label is gone, and a comment on it says so."
            )
        return True, _answer(command) + (f" But: {problems[-500:]}" if problems else "")
    if done.returncode:
        return False, f"Not done: {said[-500:]}"
    return True, said or f"Sent to {command[2]}. Its agent reads it on its next check."


class LineEditor:
    """What the person has typed so far, kept across redraws."""

    def __init__(self) -> None:
        self.text = ""

    def feed(self, typed: str) -> str | None:
        """Take keys as they come. Returns the line when it is entered; a paste stays one line."""
        typed = ESCAPES.sub("", typed).replace("\r", "\n")
        entered = typed.endswith("\n")
        for c in typed.rstrip("\n"):
            if c in "\x7f\b":
                self.text = self.text[:-1]
            elif c == "\x15":
                self.text = ""
            else:
                self.text += c if c.isprintable() else " "
        if not entered:
            return None
        line, self.text = self.text.strip(), ""
        return line


@contextmanager
def keys() -> Iterator[Callable[[float], str]]:
    """Read keys without waiting for Enter. Yields read(seconds), which returns what was typed by then."""
    fd = sys.stdin.fileno()
    before = termios.tcgetattr(fd)

    def read(seconds: float) -> str:
        ready, _, _ = select.select([fd], [], [], seconds)
        return os.read(fd, 65536).decode(errors="ignore") if ready else ""

    try:
        tty.setcbreak(fd)
        yield read
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, before)


def make_server(
    port: int,
    config: str,
    page: Callable[[str], str],
    views: Callable[[str], str | None],
    check: Callable[[], str] = lambda: "",
    starter: Callable[[str, int], tuple[bool, str]] | None = None,
    terminals: Terminals | None = None,
) -> tuple[LocalServer, str]:
    """(server, link). It listens on this machine only. Only a script with the page's nonce runs.

    views gives the HTML for what the page asks for, or None. check looks at the setup again. starter starts, stops
    or looks for the practice board. Without it this is that board, which takes nothing that reaches outside.
    """
    token = secrets.token_urlsafe(24)

    class Handler(BaseHTTPRequestHandler):
        def _allowed(self) -> str | None:
            """The page asked for, if the request has the token and a local host name."""
            _, _, rest = self.path.partition("/")
            given, _, page = rest.partition("/")
            host = self.headers.get("Host", "").rsplit(":", 1)[0]
            origin = self.headers.get("Origin")
            if origin is not None and origin.partition("://")[2] != self.headers.get("Host"):
                return None
            if host in LOCAL and hmac.compare_digest(given.encode(), token.encode()):
                return page
            return None

        def _send(self, status: HTTPStatus, body: str = "", **headers: str) -> None:
            data = body.encode()
            self.send_response(status)
            for name, value in {
                "Content-Type": "text/html; charset=utf-8",
                "Content-Length": str(len(data)),
                "Cache-Control": "no-store",
                "Referrer-Policy": "same-origin",
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "default-src 'none'",
                **headers,
            }.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            asked = self._allowed()
            if asked == "":
                nonce = secrets.token_urlsafe(16)
                self._send(
                    HTTPStatus.OK,
                    page(nonce),
                    **{
                        "Content-Security-Policy": (
                            "default-src 'none'; style-src 'unsafe-inline'; connect-src 'self'; "
                            f"script-src 'nonce-{nonce}'; form-action 'none'; base-uri 'none'; "
                            "frame-ancestors 'none'"
                        )
                    },
                )
            elif asked in SCRIPTS:
                body = (WEB / SCRIPTS[asked]).read_text(encoding="utf-8")
                self._send(HTTPStatus.OK, body, **{"Content-Type": "text/javascript; charset=utf-8"})
            else:
                view = views(asked) if asked else None
                self._send(HTTPStatus.NOT_FOUND if view is None else HTTPStatus.OK, view or "")

        def _terminal(self, size: int) -> None:
            """The page's terminal. Only a request that says it comes from the page itself is taken."""
            try:
                asked = json.loads(self.rfile.read(size))
            except ValueError:
                asked = None
            if terminals is None or not isinstance(asked, dict) or self.headers.get("Origin") is None:
                self._send(HTTPStatus.NOT_FOUND)
                return
            if asked.get("act") != "read":
                done, said = terminals.handle(asked)
                status = HTTPStatus.OK if done else HTTPStatus.BAD_REQUEST
                self._send(status, json.dumps(said), **{"Content-Type": "application/json"})
                return
            frames = terminals.read(str(asked.get("key", "")))
            if frames is None:
                self._send(HTTPStatus.NOT_FOUND)
                return
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/x-ndjson")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            with closing(frames), suppress(OSError):
                for frame in frames:
                    self.wfile.write(json.dumps(frame).encode() + b"\n")
                    self.wfile.flush()

        def do_POST(self) -> None:
            size = self.headers.get("Content-Length", "")
            page_asked = self._allowed()
            if page_asked not in ("", "terminal") or not size.isdigit() or int(size) > MAX_BODY:
                self.close_connection = True
                self._send(HTTPStatus.NOT_FOUND)
                return
            if page_asked == "terminal":
                self._terminal(int(size))
                return
            sent = parse_qs(self.rfile.read(int(size)).decode(errors="replace"))
            key = " ".join(sent.get("key", [""])[0].split())
            line = sent.get("line", [""])[0].strip()
            if not key and line.startswith(KEYS):
                done, said = take_keys(config, line.removeprefix(KEYS))
                status = HTTPStatus.OK if done else HTTPStatus.BAD_REQUEST
                self._send(status, said, **{"Content-Type": "text/plain; charset=utf-8"})
                return
            if not key and starter and line in PRACTICE:
                done, said = starter(line.partition(" ")[2], server.server_port + 1)
                status = HTTPStatus.OK if done else HTTPStatus.BAD_REQUEST
                self._send(status, said, **{"Content-Type": "text/plain; charset=utf-8"})
                return
            if starter is None:
                line = made_up_tools(line)
            if starter is None and reaches_outside(line):
                said = "Not done: the practice board runs no command, asks no web address and keeps its made-up tools."
                self._send(HTTPStatus.BAD_REQUEST, said, **{"Content-Type": "text/plain; charset=utf-8"})
                return
            as_typed = (
                "recur ",
                "new ",
                "plan ",
                "settings ",
                "settings-check ",
                "settings-idle ",
                "setup-chat ",
                "repos-add ",
                "setup-look ",
                "todo ",
                "suggest ",
                "ops ",
                "teach ",
                "seen ",
            )
            if not line.startswith((*as_typed, *(f"{one} " for one in ENVIRONMENTS))):
                line = "\n".join(" ".join(one.split()) for one in line.splitlines()).strip()
            if not key and line == "check":
                self._send(HTTPStatus.OK, check(), **{"Content-Type": "text/plain; charset=utf-8"})
                return
            for_all = line in ("halt", "resume", "ready", "ready --now", "environments", "models") or line.startswith((
                "claim ",
                "recur ",
                "new ",
                "suggest ",
                "ops ",
                "teach ",
                "seen ",
                "plan ",
                "settings ",
                "settings-check ",
                "settings-idle ",
                "setup-chat ",
                "environments-set ",
                "environments-check ",
                "repos-in ",
                "repos-add ",
                "setup-look ",
                "todo ",
                "overnight ",
                "lineup ",
                "investigate ",
                "leaveline ",
                "features ",
            ))
            command = parse_for(key, line) if key else parse(line) if for_all else None
            done, said = execute(config, command) if command else (False, TICKET_HELP if key else GLOBAL_HELP)
            self._send(
                HTTPStatus.OK if done else HTTPStatus.BAD_REQUEST, said, **{"Content-Type": "text/plain; charset=utf-8"}
            )

        def log_message(self, format: str, *args: object) -> None:
            """Keep the token out of the terminal's log."""

    server = LocalServer((LOCAL[0], port), Handler)
    return server, f"http://{LOCAL[0]}:{server.server_port}/{token}/"
