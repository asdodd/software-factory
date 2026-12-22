"""Try the board on made-up tickets, with nothing real behind it.

    python3 -B -m factory.board_sim                 # a page with tickets in every column
    python3 -B -m factory.board_sim --tickets 40    # a crowded one; 0 for an empty one

The supervisor, the runners and the board are the real ones. Only the tracker
(a JSON file) and Claude (factory/sim_agent.py) are stand-ins, so it calls no
model and no network. Every run starts from the same tickets in a new temporary
folder, which holds the halt flag too, and deletes the folder when it stops.

What you do on the page goes to the supervisor, as on the real board. In the
terminal you play everyone else: merge <KEY>, fail <KEY>, comment <KEY> <text>,
or open <KEY>, which opens an MR for a branch that has none.
The links open stand-ins for the ticket's and the MR's own pages.
"""

import argparse
import json
import os
import queue
import signal
import sys
import tempfile
import threading
import time
import uuid
import webbrowser
from contextlib import redirect_stdout
from dataclasses import dataclass, field
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from factory import ci, inbox
from factory.agent import MR_REVIEW, Runner
from factory.board import PORT, Sources, make_board
from factory.config import load_config
from factory.driver import PERSON, person_drives
from factory.sim_agent import say, write_state
from factory.store import read_record, write_atomic, write_record
from factory.supervisor import load
from factory.tracker import CLAIMED, READY

KIT = Path(__file__).parent.parent
ME = "you"
REPOS = ("portal", "billing", "search")
SUBCONTRACTOR = "payroll-by-acme"
MAX_AGENTS = 3
CI_STEPS = 3
CHECK_SECONDS = 0.5
REFRESH_SECONDS = 2
JOIN_SECONDS = 15
SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
WORLD_HELP = ("Here you play everyone else: merge <KEY>, fail <KEY> (its CI), comment <KEY> <text>, "
              "or open <KEY> (an MR for its branch that has none)")
APPROVAL = "plan approval"
QUESTION = "an answer: should an expired link show an error, or send a new link?"


@dataclass(frozen=True)
class Case:
    """One starting situation. Without a state, it is a ready ticket nobody has claimed."""

    title: str
    state: tuple[str, str, str] | None = None
    said: str = ""
    minutes: int = 0
    mr: dict | None = None
    also: tuple[str, ...] = ()
    branch: str = ""
    record: dict = field(default_factory=dict)
    chat_idle: int | None = None
    retry_steps: int = 0
    broken: bool = False
    dead: bool = False


CASES = (
    Case("Login page loops after a password reset"),
    Case("Move invoices to the new tax service", ("plan (pass)", "build", APPROVAL),
         "The plan is ready. It changes the tax rounding, so I need your approval before I build it.", 25),
    Case("Reset links stop working after a day", ("plan (pass)", "build", QUESTION),
         "One question before I build: should an expired link show an error, or send a new link?", 50),
    Case("Search ignores accents", ("respond (pass)", "respond", MR_REVIEW),
         "I handled the review's finding. CI is running on the last push.", 90, {"will": "passed"}),
    Case("Export drops the last row", ("respond (pass)", "respond", MR_REVIEW),
         "The MR is open and its CI is running.", 120, {"will": "failed"}),
    Case("Rename the billing settings page", ("respond (pass)", "respond", MR_REVIEW),
         "The MR is open.", 180, {"will": "passed", "conflict": True}),
    Case("Upgrade the PDF library", ("build (fail)", "build", "nothing"),
         "The build fails before my change: the compiler is missing.", 60,
         record={"failures": 5, "last_error": "exit code 3"}, broken=True),
    Case("Cache the search index", ("build (running)", "build", "nothing"),
         "I'm profiling the index build.", 240, record={"restarts": 3}, dead=True),
    Case("Show totals in the user's currency", ("plan (pass)", "build", "nothing"),
         "I'm about to start building.", 10, record={"failures": 1, "last_error": "rate limited"}, retry_steps=5),
    Case("Tidy the signup form", ("build (running)", "test", "nothing"),
         "I changed the form's layout. Want me to shorten the labels too?", 15, chat_idle=0),
    Case("Speed up the nightly report", ("plan (pass)", "build", "your choice between two designs"),
         "Both designs work. The first is simpler and the second is faster. Which do you want?", 200, chat_idle=40),
    Case("Add a search box to the help page"),
    Case("Drop the old payment form", ("respond (pass)", "respond", MR_REVIEW),
         "The MR is open and its CI is running.", 300, {"will": "canceled"}),
    Case("Fix the typo on the pricing page", ("respond (pass)", "respond", MR_REVIEW),
         "The MR is merged. Nothing is left for me to do.", 400, {"state": "merged"}),
    Case("Send employee numbers to payroll", ("respond (pass)", "respond", MR_REVIEW),
         "Two MRs are open. I pushed a branch to the subcontractor's repo and opened no MR there.", 45,
         {"will": "passed"}, also=("portal",), branch=SUBCONTRACTOR),
    Case("Accept longer names in payroll", ("respond (pass)", "respond", MR_REVIEW),
         "I pushed a branch to the subcontractor's repo and opened no MR.", 70, branch=SUBCONTRACTOR),
)


def make_site(tracker: Path) -> ThreadingHTTPServer:
    """Stands in for the pages of Jira and GitLab that the board links to."""
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            tickets = json.loads(tracker.read_text())["tickets"]
            kind, _, name = self.path.strip("/").partition("/")
            head, lines = f"No such page: {name}", []
            for key, ticket in tickets.items():
                if kind == "tickets" and name == key:
                    head, lines = f"{key}: {ticket['text']}", [f"Labels: {', '.join(ticket['labels'])}"]
                    lines += [f"{c['author']}: {c['text']}" for c in ticket["comments"]]
                for mr in ticket.get("mrs", []) if kind == "mrs" else []:
                    if name == f"{mr['repo']}/{mr['number']}":
                        head = f"{mr['repo']} MR {mr['number']}: {ticket['text']}"
                        status = "in queue" if mr["ci"]["queued"] else mr["ci"]["status"]
                        lines = [f"State: {mr['state']}", f"CI: {status}", f"For {key}"]
                for branch in ticket.get("branches", []) if kind == "branches" else []:
                    if name == f"{branch['repo']}/{branch['name']}":
                        head, lines = f"{branch['repo']} branch {branch['name']}", [f"For {key}"]
            page = (f'<!DOCTYPE html><meta charset="utf-8"><title>{escape(head)}</title><h1>{escape(head)}</h1>'
                    + "".join(f"<p>{escape(line)}</p>" for line in lines)
                    + "<p><em>A stand-in page from factory.board_sim.</em></p>").encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(page)))
            self.end_headers()
            self.wfile.write(page)

        def log_message(self, format: str, *args: object) -> None:
            """Keep page views out of the terminal."""

    return ThreadingHTTPServer(("127.0.0.1", 0), Handler)


def config_text(root: Path, pace: float) -> str:
    agent = [sys.executable, "-B", "-P", str(KIT / "factory" / "sim_agent.py"), str(root), str(pace),
             "{key}", "{session}", "{prompt}"]
    sections: dict[str, dict] = {
        "supervisor": {"state_dir": str(root / "state"), "control_dir": str(root / "control"), "poll_minutes": 0,
                       "conflict_minutes": 0, "max_agents": MAX_AGENTS, "max_tickets": 1000},
        "scope": {"mode": "mine", "user": ME, "projects": ["SIM"], "repos": [*REPOS, SUBCONTRACTOR]},
        "tracker": {"kind": "file", "path": str(root / "tracker.json")},
        "launcher": {"start": ["true"], "stop": ["true"]},
        "agent": {"first": agent, "resume": agent, "model_args": [], "tickets_dir": str(root / "tickets"),
                  "quiet_minutes": 0, "heartbeat_seconds": 5, "checkpoint_seconds": 10},
    }
    return "\n".join(f"[{name}]\n" + "".join(f"{k} = {json.dumps(v)}\n" for k, v in values.items())
                     for name, values in sections.items())


class Simulation:
    def __init__(self, root: Path, tickets: int, pace: float, site: str):
        self.root, self.pace, self.site = root, pace, site
        self.config = root / "factory.toml"
        self.config.write_text(config_text(root, pace))
        self.state, self.tickets = root / "state", root / "tickets"
        self.tracker = root / "tracker.json"
        self.agent = load_config(self.config)["agent"]
        self.supervisor = load(str(self.config))
        self.dead: set[str] = set()
        self.runners: dict[str, tuple[Runner, threading.Thread]] = {}
        self.typed: queue.Queue[str] = queue.Queue()
        self.closing = threading.Event()
        self.loop = threading.Thread(target=self._loop, daemon=True)
        self._seed(tickets)

    def _seed(self, count: int) -> None:
        now = time.time()
        for repo in (*REPOS, SUBCONTRACTOR):
            ci.learn(self.state, repo, self.pace * CI_STEPS)
        found: dict[str, dict] = {}
        for i in range(count):
            key, case, repo = f"SIM-{i + 1}", CASES[i % len(CASES)], REPOS[i % len(REPOS)]
            mine = [repo, *case.also] if case.mr or not case.branch else []
            repos = [*mine, case.branch] if case.branch else mine
            found[key] = {"repos": repos, "assignee": ME, "text": case.title, "comments": [],
                          "url": f"{self.site}/tickets/{key}",
                          "labels": [READY, CLAIMED] if case.state else [READY]}
            if case.mr:
                found[key]["mrs"] = [self._mr(r, i + 1, now, **case.mr) for r in mine]
            if case.branch:
                found[key]["branches"] = [{"repo": case.branch, "name": f"ai/{key}",
                                           "url": f"{self.site}/branches/{case.branch}/ai/{key}"}]
            if case.state:
                self._track(key, case, case.state, repos, now)
        self._save(found)

    def _track(self, key: str, case: Case, state: tuple[str, str, str], repos: list[str], now: float) -> None:
        session = str(uuid.uuid4())
        write_state(self.tickets / key, *state)
        say(self.root, session, case.said)
        record = {"key": key, "repos": repos, "started": now - case.minutes * 60, "heartbeat": now,
                  "reviews": 1 if case.mr else 0, "last_wake": now, **case.record}
        if case.chat_idle is not None:
            record.update(driver=PERSON, chat=session, heartbeat=now - case.chat_idle * 60)
        else:
            record["sessions"] = {"work": session}
            if state[2] != "nothing":
                record["waiting"] = state[2]
        if case.dead:
            record.update(heartbeat=now - 3600, restarted=now - 3700)
            self.dead.add(key)
        if case.broken:
            (self.tickets / key / "broken").touch()
        if case.retry_steps:
            record["retry_at"] = now + case.retry_steps * self.pace
            inbox.enqueue(self.state, key, "continue", "The last run ended early. Next: build")
        write_record(self.state, key, record)

    def _mr(self, repo: str, number: int, now: float, will: str = "passed", conflict: bool = False,
            state: str = "open") -> dict:
        return {"repo": repo, "number": number, "sha": uuid.uuid4().hex, "state": state, "conflict": conflict,
                "url": f"{self.site}/mrs/{repo}/{number}",
                "will": will, "ci": {"id": uuid.uuid4().hex, "status": "running", "started": now, "queued": True}}

    def _load(self) -> dict:
        return json.loads(self.tracker.read_text())["tickets"]

    def _save(self, tickets: dict) -> None:
        write_atomic(self.tracker, json.dumps({"tickets": tickets}))

    def world(self, now: float) -> None:
        """What happens outside the factory: pushes reach their MR, and CI finishes."""
        tickets = self._load()
        changed = False
        for number, (key, ticket) in enumerate(tickets.items(), 1):
            pushed = self.tickets / key / "pushed"
            if pushed.exists():
                pushed.unlink()
                mrs = [self._mr(mr["repo"], mr["number"], now) if mr["state"] == "open" else mr
                       for mr in ticket.get("mrs", [])]
                ticket["mrs"] = mrs or [self._mr(ticket["repos"][0], number, now)]
                changed = True
            for mr in ticket.get("mrs", []):
                run = mr["ci"]
                if run["queued"] and now >= run["started"] + self.pace:
                    run["queued"] = False
                    changed = True
                if run["status"] == "running" and now >= run["started"] + self.pace * CI_STEPS:
                    run.update(status=mr["will"], finished=run["started"] + self.pace * CI_STEPS, detail="lint")
                    changed = True
        if changed:
            self._save(tickets)

    def act(self, line: str) -> str:
        """Do what a line typed in the terminal says somebody else did."""
        what, _, rest = line.strip().partition(" ")
        key, _, text = rest.strip().partition(" ")
        tickets = self._load()
        ticket = tickets.get(key)
        known = what in ("merge", "fail", "comment", "open")
        if ticket is None or not known or (what == "comment") != bool(text.strip()):
            return WORLD_HELP
        if what == "comment":
            ticket["comments"].append({"at": time.time(), "author": "reviewer", "text": text.strip()})
        elif what == "open":
            there = {mr["repo"] for mr in ticket.get("mrs", [])}
            repos = [b["repo"] for b in ticket.get("branches", []) if b["repo"] not in there]
            if not repos:
                return f"{key} has no branch without an MR"
            number = int(key.rsplit("-", 1)[1])
            ticket.setdefault("mrs", []).extend(self._mr(repo, number, time.time()) for repo in repos)
        elif not ticket.get("mrs"):
            return f"{key} has no MR yet"
        elif what == "merge":
            for mr in ticket["mrs"]:
                mr["state"] = "merged"
            ticket.update(merged=True, closed=True)
        else:
            first = ticket["mrs"][0]
            ticket["mrs"][0] = self._mr(first["repo"], first["number"], time.time(), will="failed")
        self._save(tickets)
        return f"done: {line.strip()}"

    @staticmethod
    def _factory_runs(record: dict) -> bool:
        return not (record.get("stopped") or record.get("halted") or person_drives(record))

    def _drive(self, runner: Runner) -> None:
        while not runner.stopping:
            record = read_record(self.state, runner.key)
            if not record or not self._factory_runs(record):
                return
            runner.once()
            self.closing.wait(CHECK_SECONDS)

    def _tend_runners(self) -> None:
        running = self.supervisor.running()
        for key, (runner, thread) in list(self.runners.items()):
            if not thread.is_alive():
                del self.runners[key]
            elif not runner.stopping and (key not in running or running[key].get("stopped")
                                          or running[key].get("halted")):
                runner.stop()
        for key, record in running.items():
            if key in self.runners or key in self.dead or not self._factory_runs(record):
                continue
            runner = Runner(key, self.state, MAX_AGENTS, self.agent)
            thread = threading.Thread(target=self._drive, args=(runner,), daemon=True)
            self.runners[key] = runner, thread
            thread.start()

    def tick(self) -> None:
        while not self.typed.empty():
            print(self.act(self.typed.get()), file=sys.stderr, flush=True)
        self.world(time.time())
        self.supervisor.reconcile()
        self._tend_runners()

    def _loop(self) -> None:
        while not self.closing.wait(CHECK_SECONDS):
            try:
                self.tick()
            except (OSError, ValueError) as e:
                print(f"trying again after {type(e).__name__}: {e}", file=sys.stderr, flush=True)

    def close(self) -> None:
        """End every runner before the folder goes, so that none of them writes it back."""
        self.closing.set()
        (self.root / "stop").touch()
        self.loop.join(JOIN_SECONDS)
        for runner, _ in self.runners.values():
            runner.stop()
        for _, thread in self.runners.values():
            thread.join(JOIN_SECONDS)


def _listen(typed: queue.Queue[str]) -> None:
    for line in sys.stdin:
        if line.strip():
            typed.put(line)


def _interrupt(*_: object) -> None:
    """Stop once: a second signal must not cut the cleanup short."""
    for name in SIGNALS:
        signal.signal(name, signal.SIG_IGN)
    raise KeyboardInterrupt


def simulate(root: Path, tickets: int, pace: float, port: int, show: bool) -> None:
    os.environ["CLAUDE_CONFIG_DIR"] = str(root / "claude")
    site = make_site(root / "tracker.json")
    sim = Simulation(root, tickets, pace, f"http://127.0.0.1:{site.server_port}")
    server, link = make_board(Sources.from_config(str(sim.config)), str(sim.config), port, REFRESH_SECONDS)
    print(f"Simulated board: {link}\n{WORLD_HELP}\nCtrl+C stops it and deletes the tickets.", flush=True)
    if show:
        webbrowser.open(link)
    threading.Thread(target=_listen, args=(sim.typed,), daemon=True).start()
    with open(root / "runs.log", "w") as log, redirect_stdout(log), server, site:
        threading.Thread(target=site.serve_forever, daemon=True).start()
        sim.loop.start()
        try:
            server.serve_forever()
        finally:
            sim.close()
            site.shutdown()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Try the board on made-up tickets.")
    parser.add_argument("--tickets", type=int, default=len(CASES), help="how many tickets to start with")
    parser.add_argument("--pace", type=float, default=8, help="seconds each step of a stand-in agent takes")
    parser.add_argument("--port", type=int, default=PORT + 1, help="0 picks a free one")
    parser.add_argument("--open", action="store_true", help="open the page in your default browser")
    args = parser.parse_args(argv)
    for name in SIGNALS:
        signal.signal(name, _interrupt)
    try:
        with tempfile.TemporaryDirectory(prefix="board-sim-") as folder:
            simulate(Path(folder), args.tickets, args.pace, args.port, args.open)
    except KeyboardInterrupt:
        print("Stopped, and deleted the simulated tickets.")
    except OSError as e:
        print(f"could not serve on port {args.port}: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
