"""Reconcile running agents against ticket state, behind a persistent halt flag.

Stateless: each run reads the tracker, the session records and the halt
flag, works out what should change, and prints it. Only --apply makes the
changes. A systemd timer (or any scheduler) runs `reconcile --apply`.
Claimed tickets each get a lingering agent (factory.agent) that sleeps until
its inbox has events; max_tickets caps claims, max_agents caps awake agents.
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
from factory.tracker import CLAIMED, Ticket, Tracker, make_tracker

DEFAULTS = {"max_agents": 1, "max_tickets": 5, "lease_minutes": 120, "state_dir": "state/supervisor"}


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
        return self.all or ticket.repo in self.repos or ticket.key in self.tickets


class Launcher:
    def __init__(self, start: list[str], stop: list[str]):
        self.start_cmd, self.stop_cmd = start, stop

    def _run(self, cmd: list[str], key: str) -> None:
        subprocess.run([part.format(key=key) for part in cmd], check=True)

    def start(self, key: str) -> None:
        self._run(self.start_cmd, key)

    def stop(self, key: str) -> None:
        self._run(self.stop_cmd, key)


class Supervisor:
    def __init__(self, tracker: Tracker, launcher: Launcher, state_dir: str | Path,
                 max_tickets: int = 5, lease_minutes: float = 120):
        self.tracker = tracker
        self.launcher = launcher
        self.state = Path(state_dir)
        self.sessions = self.state / "sessions"
        self.max_tickets = max_tickets
        self.lease = lease_minutes * 60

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
            elif now - record["heartbeat"] > self.lease:
                actions.append(Action("stop", key, "heartbeat stopped; lease expired"))
        slots = self.max_tickets - (len(running) - len(actions))
        for ticket in self.tracker.ready():
            if slots <= 0:
                break
            if ticket.key in running or CLAIMED in ticket.labels or ticket.has_status:
                continue
            if halt.covers(ticket):
                continue
            actions.append(Action("start", ticket.key, "ai-ready and unclaimed"))
            slots -= 1
        return actions

    def apply(self, actions: list[Action], now: float | None = None) -> None:
        now = time.time() if now is None else now
        for action in actions:
            if action.kind == "start":
                self.tracker.add_label(action.key, CLAIMED)
                write_record(self.state, action.key, {"key": action.key, "started": now, "heartbeat": now})
                inbox.enqueue(self.state, action.key, "start", "Ticket claimed for you; start it.", at=now)
                self.launcher.start(action.key)
                continue
            self.launcher.stop(action.key)
            _record_path(self.state, action.key).unlink()
            inbox.drop(self.state, action.key)
            if action.kind == "stop":
                self.tracker.remove_label(action.key, CLAIMED)
                self.tracker.comment(action.key, f"Factory supervisor released the claim: {action.reason}.")


def load(path: str) -> Supervisor:
    cfg = load_config(path)
    sup = cfg["supervisor"]
    return Supervisor(
        tracker=make_tracker(cfg["tracker"]),
        launcher=Launcher(cfg["launcher"]["start"], cfg["launcher"]["stop"]),
        state_dir=sup["state_dir"],
        max_tickets=sup["max_tickets"],
        lease_minutes=sup["lease_minutes"],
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
        actions = sv.plan()
        for a in actions:
            print(a)
        if args.apply:
            sv.apply(actions)
        elif actions:
            print("dry run: pass --apply to make these changes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
