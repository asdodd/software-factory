"""Reconcile running agents against ticket state, behind a persistent halt flag.

Stateless: each run reads the tracker, the session records and the halt
flag, works out what should change, and prints it. Only --apply makes the
changes. A systemd timer (or any scheduler) runs `reconcile --apply`.
Claimed tickets each get a lingering agent (factory.agent) that sleeps until
its inbox has events; max_tickets caps claims, max_agents caps awake agents.
Each run also polls the tracker for changes on claimed tickets and puts them
in their inboxes. Only tickets inside the configured scope are claimed.
"""

import argparse
import json
import subprocess
import sys
import time
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from factory import inbox
from factory.tracker import CLAIMED, Scope, Ticket, Tracker, make_tracker

FACTORY = "[factory]"
CLAIM = f"{FACTORY} claim:"
RELEASED = f"{FACTORY} released:"
BACKED_OFF = f"{FACTORY} backed off:"

DEFAULTS = {"max_agents": 1, "max_tickets": 5, "lease_minutes": 15, "max_restarts": 3,
            "state_dir": "state/supervisor"}
ATTENTION = "ai-task::needs-attention"


def load_config(path: str | Path) -> dict:
    cfg = tomllib.loads(Path(path).read_text())
    cfg["supervisor"] = {**DEFAULTS, **cfg.get("supervisor", {})}
    return cfg


def _record_path(state_dir: str | Path, key: str) -> Path:
    return Path(state_dir) / "sessions" / f"{key}.json"


def read_record(state_dir: str | Path, key: str) -> dict:
    path = _record_path(state_dir, key)
    return json.loads(path.read_text()) if path.exists() else {}


def write_record(state_dir: str | Path, key: str, record: dict) -> None:
    path = _record_path(state_dir, key)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(record) + "\n")
    tmp.rename(path)


def touch_heartbeat(state_dir: str | Path, key: str, now: float | None = None) -> None:
    record = read_record(state_dir, key)
    if record:
        record["heartbeat"] = time.time() if now is None else now
        record.pop("restarts", None)
        record.pop("flagged", None)
        write_record(state_dir, key, record)


@dataclass(frozen=True)
class Action:
    kind: str
    key: str
    reason: str

    def __str__(self) -> str:
        return f"{self.kind} {self.key}: {self.reason}"


@dataclass
class Halt:
    all: bool = False
    repos: list[str] = field(default_factory=list)
    tickets: list[str] = field(default_factory=list)

    def covers(self, ticket: Ticket) -> bool:
        return self.all or ticket.key in self.tickets or any(r in self.repos for r in ticket.repos)


class Launcher:
    def __init__(self, start: list[str], stop: list[str], restart: list[str] | None = None):
        self.start_cmd, self.stop_cmd, self.restart_cmd = start, stop, restart

    def _run(self, cmd: list[str], key: str) -> None:
        subprocess.run([part.format(key=key) for part in cmd], check=True)

    def start(self, key: str) -> None:
        self._run(self.start_cmd, key)

    def stop(self, key: str) -> None:
        self._run(self.stop_cmd, key)

    def restart(self, key: str) -> None:
        if self.restart_cmd:
            self._run(self.restart_cmd, key)
        else:
            self.stop(key)
            self.start(key)


class Supervisor:
    def __init__(self, tracker: Tracker, launcher: Launcher, state_dir: str | Path,
                 max_tickets: int = 5, lease_minutes: float = 15, scope: Scope | None = None,
                 max_restarts: int = 3):
        self.tracker = tracker
        self.scope = scope
        self.launcher = launcher
        self.state = Path(state_dir)
        self.sessions = self.state / "sessions"
        self.max_tickets = max_tickets
        self.lease = lease_minutes * 60
        self.max_restarts = max_restarts

    def halt(self) -> Halt:
        path = self.state / "halt.json"
        return Halt(**json.loads(path.read_text())) if path.exists() else Halt()

    def set_halt(self, halt: Halt) -> None:
        self.state.mkdir(parents=True, exist_ok=True)
        (self.state / "halt.json").write_text(json.dumps(halt.__dict__) + "\n")

    def running(self) -> dict[str, dict]:
        if not self.sessions.exists():
            return {}
        return {p.stem: json.loads(p.read_text()) for p in sorted(self.sessions.glob("*.json"))}

    def heartbeat(self, key: str, now: float | None = None) -> None:
        touch_heartbeat(self.state, key, now)

    def prompt(self, key: str, text: str) -> None:
        if not read_record(self.state, key):
            raise SystemExit(f"{key} has no lingering agent")
        inbox.enqueue(self.state, key, "user", text)

    def plan(self, now: float | None = None) -> list[Action]:
        now = time.time() if now is None else now
        halt = self.halt()
        actions = []
        running = self.running()
        for key, record in running.items():
            ticket = self.tracker.get(key)
            if halt.covers(ticket):
                actions.append(Action("stop", key, "halted"))
            elif ticket.closed and ticket.merged:
                actions.append(Action("retire", key, "merged and closed"))
            elif CLAIMED not in ticket.labels:
                actions.append(Action("stop", key, "a person removed ai-claimed"))
            elif now - record["heartbeat"] > self.lease and not record.get("flagged"):
                restarts = record.get("restarts", 0)
                if restarts < self.max_restarts:
                    actions.append(Action("restart", key, f"no heartbeat; restart {restarts + 1} of {self.max_restarts}"))
                else:
                    actions.append(Action("flag", key, f"no heartbeat after {restarts} restarts; claim kept"))
        problem = self.scope.problem() if self.scope else "no [scope] in config; starting nothing"
        if problem:
            actions.append(Action("skip", "-", problem))
            return actions
        freed = sum(1 for a in actions if a.kind in ("stop", "retire"))
        slots = self.max_tickets - (len(running) - freed)
        for ticket in self.tracker.ready(self.scope):
            if slots <= 0:
                break
            if ticket.key in running or CLAIMED in ticket.labels or ticket.has_status:
                continue
            if halt.covers(ticket) or not self.scope.admits(ticket):
                continue
            if self.tracker.has_ai_work(ticket.key):
                actions.append(Action("skip", ticket.key, "an ai/<KEY> branch or MR already exists"))
                continue
            actions.append(Action("start", ticket.key, f"ai-ready, unclaimed, in scope ({self.scope.mode})"))
            slots -= 1
        return actions

    def _claimant(self, key: str) -> str | None:
        claimant = None
        for c in self.tracker.comments(key):
            if c["text"].startswith(RELEASED):
                claimant = None
            elif c["text"].startswith(CLAIM) and claimant is None:
                claimant = c["author"]
        return claimant

    def _claim(self, key: str) -> bool:
        user = self.scope.user
        if self.tracker.get(key).assignee is None:
            self.tracker.assign(key, user)
        self.tracker.comment(key, f"{CLAIM} {user}'s factory agent is taking this ticket.")
        winner = self._claimant(key)
        ticket = self.tracker.get(key)
        if winner != user or (self.scope.mode != "any" and ticket.assignee != user):
            other = winner if winner != user else ticket.assignee
            self.tracker.comment(key, f"{BACKED_OFF} {user}'s agent left it; {other} got there first.")
            return False
        return True

    def _own(self, event: dict) -> bool:
        return event.get("text", "").startswith(FACTORY)

    def poll(self, apply: bool = True) -> list[Action]:
        actions = []
        for key, record in self.running().items():
            cursor = self.state / "cursors" / key
            since = float(cursor.read_text()) if cursor.exists() else record["started"]
            found = self.tracker.changes(key, since)
            if not found:
                continue
            news = [e for e in found if not self._own(e)]
            if news:
                actions.append(Action("deliver", key, f"{len(news)} new event(s)"))
            if apply:
                for e in news:
                    inbox.enqueue(self.state, key, e["kind"], f"{e.get('author', '?')}: {e['text']}", at=e["at"])
                cursor.parent.mkdir(parents=True, exist_ok=True)
                cursor.write_text(str(max(e["at"] for e in found)))
        return actions

    def apply(self, actions: list[Action], now: float | None = None) -> None:
        now = time.time() if now is None else now
        for action in actions:
            if action.kind == "skip":
                continue
            if action.kind == "start":
                if not self._claim(action.key):
                    continue
                self.tracker.add_label(action.key, CLAIMED)
                write_record(self.state, action.key, {"key": action.key, "started": now, "heartbeat": now})
                inbox.enqueue(self.state, action.key, "start", "Ticket claimed for you; start it.", at=now)
                self.launcher.start(action.key)
                continue
            if action.kind == "restart":
                record = read_record(self.state, action.key)
                record["restarts"] = record.get("restarts", 0) + 1
                record["heartbeat"] = now
                write_record(self.state, action.key, record)
                self.launcher.restart(action.key)
                continue
            if action.kind == "flag":
                record = read_record(self.state, action.key)
                record["flagged"] = True
                write_record(self.state, action.key, record)
                self.tracker.add_label(action.key, ATTENTION)
                self.tracker.comment(action.key, f"{FACTORY} The agent stopped responding and did not come back after "
                                                 f"{record.get('restarts', 0)} restarts. It still holds the ticket; a "
                                                 f"person needs to look at the machine, or remove ai-claimed to free it.")
                continue
            self.launcher.stop(action.key)
            _record_path(self.state, action.key).unlink()
            inbox.drop(self.state, action.key)
            (self.state / "cursors" / action.key).unlink(missing_ok=True)
            if action.kind == "stop":
                self.tracker.remove_label(action.key, CLAIMED)
                self.tracker.comment(action.key, f"{RELEASED} {action.reason}.")


def load(path: str) -> Supervisor:
    cfg = load_config(path)
    sup = cfg["supervisor"]
    scope = Scope.from_config(cfg["scope"]) if "scope" in cfg else None
    return Supervisor(
        tracker=make_tracker(cfg["tracker"], scope.user if scope else ""),
        scope=scope,
        launcher=Launcher(cfg["launcher"]["start"], cfg["launcher"]["stop"], cfg["launcher"].get("restart")),
        state_dir=sup["state_dir"],
        max_tickets=sup["max_tickets"],
        lease_minutes=sup["lease_minutes"],
        max_restarts=sup["max_restarts"],
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", default="factory.toml")
    sub = parser.add_subparsers(dest="cmd", required=True)
    rec = sub.add_parser("reconcile", help="print, or with --apply make, the changes")
    rec.add_argument("--apply", action="store_true")
    for name in ("halt", "resume"):
        p = sub.add_parser(name, help=f"{name} everything, or one repo or ticket")
        scope = p.add_mutually_exclusive_group()
        scope.add_argument("--repo")
        scope.add_argument("--ticket")
    beat = sub.add_parser("heartbeat", help="record that a ticket's agent is alive")
    beat.add_argument("key")
    say = sub.add_parser("prompt", help="put a message in a ticket's inbox; its agent wakes on it")
    say.add_argument("key")
    say.add_argument("text")
    sub.add_parser("status", help="print the halt flag and running sessions")
    args = parser.parse_args(argv)
    sv = load(args.config)

    if args.cmd == "heartbeat":
        sv.heartbeat(args.key)
    elif args.cmd == "prompt":
        sv.prompt(args.key, args.text)
    elif args.cmd == "status":
        print(json.dumps({"halt": sv.halt().__dict__, "running": sv.running()}, indent=2))
    elif args.cmd in ("halt", "resume"):
        halt = sv.halt()
        on = args.cmd == "halt"
        if args.repo:
            halt.repos = sorted(set(halt.repos) | {args.repo} if on else set(halt.repos) - {args.repo})
        elif args.ticket:
            halt.tickets = sorted(set(halt.tickets) | {args.ticket} if on else set(halt.tickets) - {args.ticket})
        else:
            halt.all = on
        sv.set_halt(halt)
        print(f"halt: {json.dumps(halt.__dict__)}")
        if on:
            actions = sv.plan()
            sv.apply([a for a in actions if a.kind != "start"])
            for a in actions:
                print(a)
    else:
        if sv.scope:
            print(f"scope: {sv.scope.mode}, user {sv.scope.user}, projects {sorted(sv.scope.projects)}")
        actions = sv.plan()
        if args.apply:
            sv.apply(actions)
        actions += sv.poll(apply=args.apply)
        for a in actions:
            print(a)
        if actions and not args.apply:
            print("dry run: pass --apply to make these changes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
