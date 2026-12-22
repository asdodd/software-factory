"""The board's text entry: what a person can type, in the terminal or on the served page.

A typed line becomes one supervisor command, so the board can do nothing that
`factory.supervisor` would refuse. The page is served to this machine only, and
only to someone who has the link, which holds a new random token each time.
"""

import hmac
import os
import re
import secrets
import select
import subprocess
import sys
import termios
import tty
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from html import escape
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

from factory.supervisor import KEY

KIT = Path(__file__).parent.parent
HELP = "Type: <KEY> <message>, takeback <KEY>, handoff <KEY>, halt [<KEY>] or resume [<KEY>]"
TIMEOUT_SECONDS = 300
MAX_BODY = 64 * 1024
LOCAL = ("127.0.0.1", "localhost")
ESCAPES = re.compile(r"\x1b(\[[0-?]*[ -/]*[@-~]|O.|.)?")
FORM_STYLE = """
:root { color-scheme: light dark; --bg: #f4f5f7; --ink: #1c2330; --line: #8a94a6; }
@media (prefers-color-scheme: dark) { :root { --bg: #14181f; --ink: #e8ebf0; --line: #6b7689; } }
body { margin: 0; height: 100vh; display: flex; flex-direction: column; background: var(--bg); color: var(--ink);
  font: 14px/1.45 system-ui, sans-serif; }
form { display: flex; flex-wrap: wrap; gap: 8px; padding: 16px 20px 0; }
label { flex-basis: 100%; }
input, button { font: inherit; font-size: 16px; padding: 8px 10px; border: 1px solid var(--line); border-radius: 6px;
  background: transparent; color: inherit; }
input { flex: 1; min-width: 0; }
p { margin: 8px 20px 0; min-height: 1.45em; overflow-wrap: anywhere; }
iframe { flex: 1; border: 0; }
"""


def parse(line: str) -> list[str] | None:
    """The supervisor's arguments for a typed line, or None if it isn't a command."""
    first, _, rest = line.strip().partition(" ")
    rest = rest.strip()
    if first in ("halt", "resume"):
        if not rest:
            return [first]
        return [first, "--ticket", rest] if KEY.fullmatch(rest) else None
    if first in ("takeback", "handoff"):
        if not KEY.fullmatch(rest):
            return None
        return [first, rest, "--confirmed"] if first == "handoff" else [first, rest]
    return ["prompt", "--", first, rest] if KEY.fullmatch(first) and rest else None


def run(config: str, line: str) -> str:
    """Do what a typed line asks, and say what happened."""
    command = parse(line)
    if command is None:
        return HELP
    try:
        done = subprocess.run([sys.executable, "-B", "-m", "factory.supervisor", "--config", config, *command],
                              capture_output=True, text=True, errors="replace", timeout=TIMEOUT_SECONDS,
                              stdin=subprocess.DEVNULL, env={**os.environ, "PYTHONPATH": str(KIT)})
    except subprocess.TimeoutExpired:
        return f"No answer after {TIMEOUT_SECONDS} seconds. Check with `factory.supervisor status`."
    said = " ".join((done.stdout + done.stderr).split())
    if done.returncode:
        return f"Not done: {said[-500:]}"
    return said or f"Sent to {command[2]}. Its agent reads it on its next check."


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


def _form(message: str) -> str:
    return ('<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            f"<title>Factory board</title><style>{FORM_STYLE}</style></head><body>"
            f'<form method="post"><label for="line">{escape(HELP)}</label>'
            '<input id="line" name="line" autocomplete="off" autofocus required><button>Send</button></form>'
            f'<p role="status">{escape(message)}</p><iframe src="cards" title="Tickets"></iframe></body></html>\n')


def make_server(port: int, config: str, cards: Callable[[], str]) -> tuple[ThreadingHTTPServer, str]:
    """(server, link). It listens on this machine only."""
    token = secrets.token_urlsafe(24)
    last = {"message": ""}

    class Handler(BaseHTTPRequestHandler):
        def _allowed(self) -> str | None:
            """The page asked for, if the request has the token and a local host name."""
            _, _, rest = self.path.partition("/")
            given, _, page = rest.partition("/")
            host = self.headers.get("Host", "").rsplit(":", 1)[0]
            if host in LOCAL and hmac.compare_digest(given.encode(), token.encode()):
                return page
            return None

        def _send(self, status: HTTPStatus, body: str = "", **headers: str) -> None:
            data = body.encode()
            self.send_response(status)
            for name, value in {
                "Content-Type": "text/html; charset=utf-8", "Content-Length": str(len(data)),
                "Cache-Control": "no-store", "Referrer-Policy": "same-origin", "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; "
                                           "frame-src 'self'; frame-ancestors 'self'", **headers}.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            page = self._allowed()
            if page == "":
                self._send(HTTPStatus.OK, _form(last["message"]))
            elif page == "cards":
                self._send(HTTPStatus.OK, cards())
            else:
                self._send(HTTPStatus.NOT_FOUND)

        def do_POST(self) -> None:
            size = self.headers.get("Content-Length", "")
            if self._allowed() != "" or not size.isdigit() or int(size) > MAX_BODY:
                self.close_connection = True
                self._send(HTTPStatus.NOT_FOUND)
                return
            line = parse_qs(self.rfile.read(int(size)).decode(errors="replace")).get("line", [""])[0]
            last["message"] = run(config, " ".join(line.split()))
            self._send(HTTPStatus.SEE_OTHER, Location=f"/{token}/")

        def log_message(self, format: str, *args: object) -> None:
            """Keep the token out of the terminal's log."""

    server = ThreadingHTTPServer((LOCAL[0], port), Handler)
    return server, f"http://{LOCAL[0]}:{server.server_port}/{token}/"
