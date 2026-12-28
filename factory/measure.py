"""Measure a factory against a made-up GitHub on this machine, with an agent that calls no model.

    python3 -B -m factory.measure [--kit PATH] [--window SECONDS]

It runs the passes, the board and five waiting agents of the factory in PATH (this one by default), and prints:

- the time from a comment, a failed CI run, a merge and a board message to the inbox and to the agent starting,
- the CPU seconds and memory of that factory while nothing happens,
- the requests an hour it counts against GitHub's limit: with nothing claimed, with five tickets, and busy.

A person's own comment is measured with the normal settings. The other tickets have quiet_minutes = 0, so that
their news isn't held before the agent starts.
"""

import argparse
import hashlib
import json
import os
import re
import resource
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from contextlib import suppress
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from factory.local_server import LocalServer
from factory.store import inbox_dir, write_record

KIT = Path(__file__).parent.parent
TOKEN = "MEASURE_TOKEN"
LIMIT = 5000
TICKETS = 5
BOARD_EVERY = 5
WARM = 10
LATENCY_TIMEOUT = 300
STUB = """import json, sys, time
from pathlib import Path
log, tickets, key, prompt = sys.argv[1:]
with open(log, "a") as out:
    out.write(json.dumps({"key": key, "at": time.time(), "prompt": prompt}) + "\\n")
folder = Path(tickets) / key
folder.mkdir(parents=True, exist_ok=True)
(folder / "STATE.md").write_text("# s\\n\\nStage: respond (pass)\\nNext: respond\\nWaiting on: MR review\\n")
time.sleep(2)
print(json.dumps({"session_id": "s"}))
"""


def stamp(at: float | None = None) -> str:
    return datetime.fromtimestamp(time.time() if at is None else at, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class FakeGitHub:
    """As much of GitHub's REST API as a pass asks for, with ETags and the limit's headers. A 304 isn't counted."""

    def __init__(self, tickets: int = TICKETS):
        self.lock = threading.Lock()
        self.counted: list[float] = []
        self.asked: list[tuple[float, str, int]] = []
        self.left: int | None = None
        self.retry_after = 0
        self.head = "main0"
        numbers = range(1, tickets + 1)
        self.issues = {n: self._issue(n) for n in numbers}
        self.pulls = {100 + n: self._pull(n) for n in numbers}
        self.comments: dict[int, list[dict]] = {}
        self.checks = {f"sha{n}": [self._check("in_progress", None)] for n in numbers}
        github = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def serve(self) -> None:
                parts = urlsplit(self.path)
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length)) if length else None
                query = {k: v[0] for k, v in parse_qs(parts.query).items()}
                with github.lock:
                    github.answer(self, parts.path, query, body)

            do_GET = do_POST = do_PATCH = do_DELETE = serve

            def log_message(self, *args: object) -> None:
                pass

        self.server = LocalServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, args=(0.05,), daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def _issue(self, n: int) -> dict:
        return {
            "number": n,
            "state": "open",
            "title": f"Ticket {n}",
            "body": "Do it.",
            "assignees": [{"login": "me"}],
            "labels": [{"name": "ai-ready"}, {"name": "ai-claimed"}],
            "created_at": stamp(),
            "updated_at": stamp(),
        }

    def _pull(self, n: int) -> dict:
        return {
            "number": 100 + n,
            "state": "open",
            "merged_at": None,
            "head": {"sha": f"sha{n}", "ref": f"ai/T-{n}"},
            "html_url": "",
            "mergeable": True,
            "mergeable_state": "clean",
            "updated_at": stamp(),
        }

    def _check(self, status: str, conclusion: str | None) -> dict:
        done = stamp() if conclusion else None
        return {"name": "test", "status": status, "conclusion": conclusion, "started_at": stamp(), "completed_at": done}

    def comment(self, number: int, author: str, text: str) -> None:
        with self.lock:
            self._add_comment(number, author, text)

    def _add_comment(self, number: int, author: str, text: str) -> None:
        found = self.comments.setdefault(number, [])
        found.append({"id": time.time_ns(), "created_at": stamp(), "user": {"login": author}, "body": text})
        self._touch(number)

    def _touch(self, number: int) -> None:
        raw = self.issues.get(number) or self.pulls[number]
        raw["updated_at"] = f"{stamp()[:-1]}.{time.time_ns() % 10**9:09d}Z"

    def finish_ci(self, n: int, conclusion: str) -> None:
        with self.lock:
            self.checks[f"sha{n}"] = [self._check("completed", conclusion)]

    def merge(self, n: int) -> None:
        with self.lock:
            self.pulls[100 + n].update(state="closed", merged_at=stamp())
            self.issues[n].update(state="closed")
            self.head = f"main{n}"
            self._touch(n)
            self._touch(100 + n)

    def route(self, method: str, path: str, query: dict, body: dict | None) -> object:
        if path in ("/user", "/repos/o/r"):
            return {"login": "me"}
        rest = path.removeprefix("/repos/o/r/")
        if method != "GET":
            found = re.fullmatch(r"issues/(\d+)/comments", rest)
            if found and body:
                self._add_comment(int(found[1]), "me", body["body"])
            return {}
        if rest == "issues":
            if "labels" in query:
                return [i for i in self.issues.values() if i["state"] == "open"]
            every = [*self.issues.values(), *({**p, "pull_request": {}} for p in self.pulls.values())]
            return sorted(every, key=lambda one: one["updated_at"], reverse=True)
        if rest == "pulls" and "head" not in query:
            newest = sorted(self.pulls.values(), key=lambda one: one["updated_at"], reverse=True)
            return newest[: int(query.get("per_page", 100))]
        if rest == "pulls":
            return [p for p in self.pulls.values() if f"o:{p['head']['ref']}" == query.get("head")]
        if rest == "commits":
            return [{"sha": self.head}]
        if rest.startswith("git/matching-refs/heads/"):
            name = rest.removeprefix("git/matching-refs/heads/")
            refs = [p["head"]["ref"] for p in self.pulls.values() if p["state"] == "open"]
            return [{"ref": f"refs/heads/{ref}"} for ref in refs if ref == name]
        if rest == "actions/runs":
            return {"workflow_runs": []}
        if found := re.fullmatch(r"commits/(\w+)/check-runs", rest):
            return {"check_runs": self.checks.get(found[1], [])}
        if re.fullmatch(r"commits/(\w+)/status", rest):
            return {"statuses": []}
        if found := re.fullmatch(r"issues/(\d+)/comments", rest):
            return self.comments.get(int(found[1]), [])
        if re.fullmatch(r"pulls/(\d+)/(comments|reviews)", rest):
            return []
        if found := re.fullmatch(r"(issues|pulls)/(\d+)", rest):
            return (self.issues if found[1] == "issues" else self.pulls).get(int(found[2]))
        return None

    def answer(self, request: BaseHTTPRequestHandler, path: str, query: dict, body: dict | None) -> None:
        now = time.time()
        found = None if self.retry_after else self.route(request.command, path, query, body)
        data = b"" if found is None else json.dumps(found).encode()
        tag = f'"{hashlib.sha256(data).hexdigest()[:20]}"'
        if self.retry_after:
            status = 429
        elif found is None:
            status = 404
        elif request.command == "GET" and request.headers.get("If-None-Match") == tag:
            status, data = 304, b""
        else:
            status = 200
        if status != 304:
            self.counted.append(now)
        self.asked.append((now, path, status))
        request.send_response(status)
        headers = {
            "ETag": tag,
            "X-RateLimit-Limit": str(LIMIT),
            "X-RateLimit-Remaining": str(LIMIT - len(self.counted) if self.left is None else self.left),
            "X-RateLimit-Reset": str(int(now) + 3600),
            "Content-Length": str(len(data)),
            **({"Retry-After": str(self.retry_after)} if self.retry_after else {}),
        }
        for name, value in headers.items():
            request.send_header(name, value)
        request.end_headers()
        request.wfile.write(data)


class Factory:
    """The passes, the board and the agents of one kit, in a folder of their own."""

    def __init__(self, kit: Path, folder: Path, tickets: int):
        self.kit, self.dir = kit, folder
        self.github = FakeGitHub(tickets)
        self.keys = [f"T-{n}" for n in range(1, tickets + 1)]
        self.env = {"PATH": os.environ["PATH"], "HOME": str(folder), TOKEN: "x"}
        self.state = folder / "state"
        self.log = folder / "agents.jsonl"
        (folder / "stub.py").write_text(STUB)
        self.config = self._write_config("factory.toml", "quiet_minutes = 0\n")
        self.normal = self._write_config("normal.toml", "")
        for key in self.keys:
            now = time.time()
            record = {"key": key, "repos": ["r"], "started": now - 1, "heartbeat": now, "sessions": {"work": "s"}}
            write_record(self.state, key, {**record, "waiting": "MR review"})
        self.running: list[subprocess.Popen] = []
        self.sampling = 0.0
        self.closing = threading.Event()

    def _write_config(self, name: str, agent: str) -> Path:
        path = self.dir / name
        command = json.dumps([
            sys.executable,
            "-B",
            str(self.dir / "stub.py"),
            str(self.log),
            str(self.dir / "tickets"),
            "{key}",
            "{prompt}",
        ])
        local = json.dumps([sys.executable, "-B", "-m", "factory.local", "--config", str(path)])[:-1]
        url = self.github.url
        path.write_text(
            f'[supervisor]\nstate_dir = "{self.state}"\nmax_agents = {TICKETS}\n'
            '[scope]\nmode = "mine"\nuser = "me"\nprojects = ["T"]\nrepos = ["r"]\n'
            f'[tickets]\nkind = "github"\nurl = "{url}"\ntoken_env = "{TOKEN}"\nissues = "o/r"\nproject = "T"\n'
            f'[code]\nkind = "github"\nurl = "{url}"\ntoken_env = "{TOKEN}"\n[code.projects]\nr = "o/r"\n'
            '[limits]\nby = "subscription"\n'
            f'[launcher]\nstart = {local}, "start", "{{key}}"]\nstop = {local}, "stop", "{{key}}"]\n'
            f'[agent]\ntickets_dir = "{self.dir / "tickets"}"\nfirst = {command}\nresume = {command}\n{agent}'
        )
        return path

    def _spawn(
        self, module: str, *args: str, config: Path | None = None, out: int = subprocess.DEVNULL
    ) -> subprocess.Popen:
        command = [sys.executable, "-B", "-m", f"factory.{module}", "--config", str(config or self.config), *args]
        started = subprocess.Popen(command, cwd=self.kit, env=self.env, stdout=out, stderr=subprocess.DEVNULL)
        self.running.append(started)
        return started

    def __enter__(self) -> "Factory":
        self._spawn("local", "passes")
        board = self._spawn("board", "--serve", "0", "--no-open", out=subprocess.PIPE)
        assert board.stdout
        link = board.stdout.readline().decode().split()[-1]
        for n, key in enumerate(self.keys):
            self._spawn("agent", key, config=self.normal if n == 0 else self.config)

        def look() -> None:
            while not self.closing.wait(BOARD_EVERY):
                with suppress(OSError), urllib.request.urlopen(f"{link}cards", timeout=10) as page:
                    page.read()

        threading.Thread(target=look, daemon=True).start()
        return self

    def __exit__(self, *_: object) -> None:
        self.closing.set()
        for one in self.running:
            one.send_signal(signal.SIGTERM)
        for one in self.running:
            try:
                one.wait(timeout=20)
            except subprocess.TimeoutExpired:
                one.kill()
                one.wait()
        self.github.close()

    def memory(self) -> float:
        """MB resident, of the factory's processes and those they started."""
        before = cpu()
        rows = subprocess.run(["ps", "-axo", "pid=,ppid=,rss="], capture_output=True, text=True).stdout.split("\n")
        self.sampling += cpu() - before
        table = [tuple(map(int, row.split())) for row in rows if row.strip()]
        mine = {one.pid for one in self.running if one.poll() is None}
        for _ in range(3):
            mine |= {pid for pid, parent, _ in table if parent in mine}
        return sum(rss for pid, _, rss in table if pid in mine) / 1024

    def arrival(self, key: str, since: float, deadline: float) -> tuple[float | None, float | None]:
        """Seconds until news reached the inbox, and until the agent started on it."""
        inbox, started = None, None
        while time.time() < deadline and started is None:
            if inbox is None and any(inbox_dir(self.state, key).glob("[!.]*.json")):
                inbox = time.time() - since
            if self.log.exists():
                runs = [json.loads(line) for line in self.log.read_text().splitlines()]
                first = next((run["at"] for run in runs if run["key"] == key and run["at"] >= since), None)
                started = None if first is None else first - since
            time.sleep(0.05)
        return inbox, started


def cpu() -> float:
    used = resource.getrusage(resource.RUSAGE_CHILDREN)
    return used.ru_utime + used.ru_stime


def steady(kit: Path, root: Path, tickets: int, window: float, busy: bool = False) -> dict:
    """Requests an hour and memory over a window after the start, and the CPU the whole run used."""
    before = cpu()
    folder = Path(tempfile.mkdtemp(dir=root))
    with Factory(kit, folder, tickets) as factory:
        time.sleep(WARM)
        began, sizes = time.time(), []
        while time.time() < began + window:
            time.sleep(1)
            sizes.append(factory.memory())
            if busy and len(sizes) % 20 == 0:
                n = len(sizes) // 20 % tickets + 1
                factory.github.comment(100 + n, "bob", "one more thing")
                factory.github.finish_ci(n, "success")
        counted = sum(began <= at < began + window for at in factory.github.counted)
    shutil.rmtree(folder, ignore_errors=True)
    return {
        "requests": round(counted * 3600 / window) if window else 0,
        "memory": round(sorted(sizes)[len(sizes) // 2]) if sizes else 0,
        "peak": round(max(sizes)) if sizes else 0,
        "cpu": cpu() - before - factory.sampling,
    }


def latencies(kit: Path, root: Path) -> dict[str, tuple[float | None, float | None]]:
    """One of each kind of news, a ticket each, a few seconds apart."""
    measured = Factory(kit, Path(tempfile.mkdtemp(dir=root)), TICKETS)
    measured.github.finish_ci(5, "success")
    with measured as factory:
        github = factory.github

        def message() -> None:
            factory._spawn("supervisor", "prompt", "T-4", "hello").wait()

        news = [
            ("your comment", "T-1", lambda: github.comment(1, "me", "please rename it")),
            ("failed CI", "T-2", lambda: github.finish_ci(2, "failure")),
            ("merge", "T-3", lambda: github.merge(3)),
            ("board message", "T-4", message),
            ("another's comment", "T-5", lambda: github.comment(5, "bob", "why?")),
        ]
        time.sleep(WARM)
        found: dict[str, tuple[float | None, float | None]] = {}
        waits = []

        def time_one(name: str, key: str, since: float) -> None:
            found[name] = factory.arrival(key, since, since + LATENCY_TIMEOUT)

        for name, key, happen in news:
            since = time.time()
            waits.append(threading.Thread(target=time_one, args=(name, key, since)))
            waits[-1].start()
            happen()
            time.sleep(3)
        for one in waits:
            one.join()
    return {name: found[name] for name, _, _ in news}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Measure a factory against a made-up GitHub.")
    parser.add_argument("--kit", type=Path, default=KIT, help="the factory to measure")
    parser.add_argument("--window", type=float, default=120, help="seconds each steady measurement lasts")
    args = parser.parse_args(argv)
    kit = args.kit.resolve()
    with tempfile.TemporaryDirectory(prefix="measure-") as folder:
        root = Path(folder)
        for name, (inbox, started) in latencies(kit, root).items():
            said = ["not in time" if s is None else f"{s:.1f} s" for s in (inbox, started)]
            print(f"{name}: inbox {said[0]}, agent started {said[1]}", flush=True)
        start = steady(kit, root, TICKETS, 0)
        idle = steady(kit, root, TICKETS, args.window)
        used = max(0.0, idle["cpu"] - start["cpu"])
        share = 100 * used / args.window
        print(f"idle, five waiting agents: {used:.2f} CPU seconds in {args.window:.0f} s ({share:.2f}% of a core)")
        print(f"memory: {idle['memory']} MB, {idle['peak']} MB at most")
        print(f"requests an hour, five tickets: {idle['requests']}")
        print(f"requests an hour, five busy tickets: {steady(kit, root, TICKETS, args.window, busy=True)['requests']}")
        print(f"requests an hour, nothing claimed: {steady(kit, root, 0, args.window)['requests']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
