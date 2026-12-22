"""Reconcile running agents against ticket state, behind a persistent halt flag.

Stateless: each run reads the tracker, the session records and the halt
flag, works out what should change, and prints it. Only --apply makes the
changes. A systemd timer (or any scheduler) runs `reconcile --apply`.
Claimed tickets each get a lingering agent (factory.agent) that sleeps until
its inbox has events; max_tickets caps claims, max_agents caps awake agents.
Each run also polls the tracker for changes on claimed tickets and puts them
in their inboxes. Only tickets inside the configured scope are claimed.

Halting reads only local files, so it works while the tracker is down. A
failure on one ticket is reported and never stops work on the others.
"""

import argparse
import fcntl
import hashlib
import json
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from factory import inbox
from factory.config import load_config
from factory.store import delete_record, log_event, read_record, update_record, write_atomic, write_record
from factory.tracker import CLAIMED, Scope, Ticket, TicketGone, Tracker, make_tracker

FACTORY = "[factory]"
CLAIM = f"{FACTORY} claim:"
RELEASED = f"{FACTORY} released:"
BACKED_OFF = f"{FACTORY} backed off:"
ATTENTION = "ai-task::needs-attention"
POLL_OVERLAP_SECONDS = 600


@dataclass(frozen=True)
class Action:
    kind: str
    key: str
    reason: str
    topic: str = ""

    def __str__(self) -> str:
        return f"{self.kind} {self.key}: {self.reason}"


@dataclass
class Halt:
    all: bool = False
    repos: list[str] = field(default_factory=list)
    tickets: list[str] = field(default_factory=list)

    def covers(self, key: str, repos: tuple[str, ...] | list[str]) -> bool:
        return self.all or key in self.tickets or any(r in self.repos for r in repos)


class Launcher:
    def __init__(self, start: list[str], stop: list[str], restart: list[str] | None = None):
        self.start_cmd, self.stop_cmd, self.restart_cmd = start, stop, restart

    def _run(self, cmd: list[str], key: str) -> None:
        subprocess.run([part.replace("{key}", key) for part in cmd], check=True)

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


def _event_id(event: dict) -> str:
    if event.get("id"):
        return str(event["id"])
    parts = [str(event.get(k, "")) for k in ("at", "kind", "author", "text")]
    return hashlib.sha256("\0".join(parts).encode()).hexdigest()[:16]


def _owners(comments: list[dict]) -> tuple[str | None, str | None]:
    """(last owner, current owner), replayed from the claim and release comments."""
    last = current = None
    for c in comments:
        if c["text"].startswith(RELEASED) and c["author"] == current:
            current = None
        elif c["text"].startswith(CLAIM) and current is None:
            last = current = c["author"]
    return last, current


class Supervisor:
    def __init__(self, tracker: Tracker, launcher: Launcher, state_dir: str | Path,
                 max_tickets: int = 5, lease_minutes: float = 15, scope: Scope | None = None,
                 max_restarts: int = 3, max_failures: int = 5, control_dir: str | Path | None = None):
        self.tracker = tracker
        self.scope = scope
        self.launcher = launcher
        self.state = Path(state_dir)
        self.control = Path(control_dir or state_dir)
        self.sessions = self.state / "sessions"
        self.max_tickets = max_tickets
        self.lease = lease_minutes * 60
        self.max_restarts = max_restarts
        self.max_failures = max_failures
        self.errors: list[str] = []

    def halt(self) -> Halt:
        """The halt flag. A flag that can't be parsed halts everything."""
        try:
            return Halt(**json.loads((self.control / "halt.json").read_text()))
        except FileNotFoundError:
            return Halt()
        except (ValueError, TypeError):
            return Halt(all=True)

    def set_halt(self, halt: Halt) -> None:
        write_atomic(self.control / "halt.json", json.dumps(halt.__dict__) + "\n")

    def running(self) -> dict[str, dict]:
        records = {p.stem: read_record(self.state, p.stem) for p in sorted(self.sessions.glob("[!.]*.json"))}
        return {key: record for key, record in records.items() if record}

    def heartbeat(self, key: str, now: float | None = None) -> None:
        update_record(self.state, key, lambda r: r.update(heartbeat=time.time() if now is None else now))

    def prompt(self, key: str, text: str) -> None:
        if not read_record(self.state, key):
            raise SystemExit(f"{key} has no lingering agent")
        inbox.enqueue(self.state, key, "user", text, author=self.scope.user if self.scope else "person",
                      from_person=True)
        log_event(self.state, "prompt", key)

    def _error(self, what: str, error: Exception) -> str:
        text = f"{what}: {type(error).__name__}: {error}"
        self.errors.append(text)
        return text

    def _halted(self) -> list[Action]:
        halt = self.halt()
        return [Action("stop", key, "halted") for key, r in self.running().items()
                if not r.get("stopped") and halt.covers(key, r.get("repos", []))]

    def _ended(self, key: str) -> Action | None:
        try:
            ticket = self.tracker.get(key)
        except TicketGone:
            return Action("stop", key, "the ticket no longer exists")
        except Exception as e:
            self._error(f"reading {key}", e)
            return None
        if ticket.closed and ticket.merged:
            return Action("retire", key, "merged and closed")
        if ticket.closed and not ticket.open_mr:
            return Action("retire", key, "closed without a merge")
        if CLAIMED not in ticket.labels:
            return Action("stop", key, "a person removed ai-claimed")
        return None

    def _restarts(self, record: dict) -> int:
        """Restarts since the agent last stayed up for a whole lease."""
        healthy = record.get("heartbeat", 0) - record.get("restarted", 0) > self.lease
        return 0 if healthy else record.get("restarts", 0)

    def _attention(self, record: dict, stale: bool) -> tuple[str, str] | None:
        """(topic, sentence) for what a person must do about this ticket, if anything."""
        if stale:
            return "heartbeat", (f"The agent stopped responding and did not come back after {record['restarts']} "
                                 "restarts. It still holds the ticket; a person needs to look at the machine, or "
                                 "remove ai-claimed to free it.")
        if record.get("failures", 0) >= self.max_failures:
            return "failures", (f"The agent's last {record['failures']} runs failed ({record.get('last_error')}), so "
                                "it stopped retrying. Reply here once the cause is fixed.")
        if record.get("waiting"):
            return f"waiting:{record['waiting']}", f"Waiting on: {record['waiting']}. Reply here to continue."
        return None

    def _tend(self, key: str, record: dict, now: float) -> list[Action]:
        stale = now - record.get("heartbeat", 0) > self.lease
        restarts = self._restarts(record)
        if stale and restarts < self.max_restarts:
            return [Action("restart", key, f"no heartbeat; restart {restarts + 1} of {self.max_restarts}")]
        need = self._attention(record, stale)
        if need and need[0] != record.get("asked"):
            return [Action("flag", key, need[1], need[0])]
        if not need and record.get("asked"):
            return [Action("clear", key, "no longer waiting on a person")]
        return []

    def plan(self, now: float | None = None) -> list[Action]:
        now = time.time() if now is None else now
        actions = self._halted()
        halted = {a.key for a in actions}
        running = self.running()
        for key, record in running.items():
            if record.get("stopped"):
                actions.append(Action("release", key, record["stopped"]))
            elif key not in halted:
                ended = self._ended(key)
                actions += [ended] if ended else self._tend(key, record, now)
        freed = sum(1 for a in actions if a.kind in ("stop", "retire", "release"))
        return actions + self._plan_starts(running, self.max_tickets - len(running) + freed, now)

    def _plan_starts(self, running: dict[str, dict], slots: int, now: float) -> list[Action]:
        if self.scope is None:
            return [Action("skip", "-", "no [scope] in config; starting nothing")]
        problem = self.scope.problem()
        if problem:
            return [Action("skip", "-", problem)]
        halt = self.halt()
        if slots <= 0 or halt.all:
            return []
        try:
            ready = self.tracker.ready(self.scope)
        except Exception as e:
            self._error("listing ready tickets", e)
            return []
        actions = []
        for ticket in ready:
            if slots <= 0:
                break
            if ticket.key in running or CLAIMED in ticket.labels or ticket.has_status:
                continue
            if halt.covers(ticket.key, ticket.repos) or not self.scope.admits(ticket):
                continue
            try:
                blocked = self._blocked(ticket, self.scope.user, now)
            except Exception as e:
                self._error(f"checking {ticket.key}", e)
                continue
            if blocked:
                actions.append(Action("skip", ticket.key, blocked))
                continue
            actions.append(Action("start", ticket.key, f"ai-ready, unclaimed, in scope ({self.scope.mode})"))
            slots -= 1
        return actions

    def _blocked(self, ticket: Ticket, user: str, now: float) -> str | None:
        comments = self.tracker.comments(ticket.key)
        claimant = self._claimant(comments, now)
        if claimant and claimant != user:
            return f"{claimant} claimed it first"
        if _owners(comments)[0] != user and self.tracker.has_ai_work(ticket):
            return "an ai/<KEY> branch or MR already exists"
        return None

    def _claimant(self, comments: list[dict], now: float) -> str | None:
        """Who holds a ticket that has no ai-claimed label: a claim that never got its label expires with the lease."""
        return _owners([c for c in comments if now - c["at"] <= self.lease])[1]

    def _claim(self, key: str, scope: Scope, now: float) -> bool:
        if self._claimant(self.tracker.comments(key), now) is None:
            self.tracker.comment(key, f"{CLAIM} {scope.user}'s factory agent is taking this ticket.")
        winner = self._claimant(self.tracker.comments(key), now)
        if winner != scope.user:
            self.tracker.comment(key, f"{BACKED_OFF} {scope.user}'s agent left it; {winner} got there first.")
            return False
        if self.tracker.get(key).assignee is None:
            self.tracker.assign(key, scope.user)
        assignee = self.tracker.get(key).assignee
        if scope.mode != "any" and assignee != scope.user:
            self.tracker.comment(key, f"{RELEASED} it is now assigned to {assignee}.")
            return False
        return True

    def poll(self, apply: bool = True) -> list[Action]:
        actions = []
        people = self.scope.trusted if self.scope else frozenset()
        for key, record in self.running().items():
            if record.get("stopped"):
                continue
            cursor = self.state / "cursors" / f"{key}.json"
            saved = json.loads(cursor.read_text()) if cursor.exists() else {"since": record["started"], "seen": []}
            since = max(record["started"], saved["since"] - POLL_OVERLAP_SECONDS)
            try:
                found = self.tracker.changes(key, since)
            except Exception as e:
                self._error(f"polling {key}", e)
                continue
            fresh = [f for f in found if _event_id(f) not in saved["seen"]]
            news = [f for f in fresh if not f["text"].startswith(FACTORY)]
            if news:
                actions.append(Action("deliver", key, f"{len(news)} new event(s)"))
            if apply and fresh:
                for n in news:
                    inbox.enqueue(self.state, key, n["kind"], n["text"], at=n["at"], author=n.get("author", "?"),
                                  from_person=n.get("author") in people)
                write_atomic(cursor, json.dumps({"since": max(f["at"] for f in found),
                                                 "seen": [_event_id(f) for f in found]}))
        return actions

    def apply(self, actions: list[Action], now: float | None = None) -> None:
        now = time.time() if now is None else now
        for action in actions:
            if action.kind == "skip":
                continue
            try:
                done = getattr(self, f"_do_{action.kind}")(action, now)
            except Exception as e:
                log_event(self.state, "error", action.key, reason=self._error(f"{action.kind} {action.key}", e))
                continue
            if done is not False:
                log_event(self.state, action.kind, action.key, reason=action.reason)

    def _do_start(self, action: Action, now: float) -> bool:
        key = action.key
        repos = self.tracker.get(key).repos
        if self.scope is None or self.halt().covers(key, repos) or not self._claim(key, self.scope, now):
            return False
        self.tracker.add_label(key, CLAIMED)
        write_record(self.state, key, {"key": key, "repos": list(repos), "started": now, "heartbeat": now})
        inbox.enqueue(self.state, key, "start", "Ticket claimed for you; start it.", at=now)
        self.launcher.start(key)
        if self.halt().covers(key, repos):
            self._do_stop(Action("stop", key, "halted"), now)
            return False
        return True

    def _do_restart(self, action: Action, now: float) -> None:
        update_record(self.state, action.key,
                      lambda r: r.update(restarts=self._restarts(r) + 1, restarted=now, heartbeat=now))
        self.launcher.restart(action.key)

    def _do_flag(self, action: Action, now: float) -> None:
        self.tracker.add_label(action.key, ATTENTION)
        self.tracker.comment(action.key, f"{FACTORY} {action.reason}")
        update_record(self.state, action.key, lambda r: r.update(asked=action.topic))

    def _do_clear(self, action: Action, now: float) -> None:
        self.tracker.remove_label(action.key, ATTENTION)
        update_record(self.state, action.key, lambda r: r.pop("asked", None))

    def _do_stop(self, action: Action, now: float) -> None:
        self.launcher.stop(action.key)
        update_record(self.state, action.key, lambda r: r.update(stopped=action.reason))
        self._do_release(action, now)

    def _do_release(self, action: Action, now: float) -> None:
        try:
            self.tracker.remove_label(action.key, CLAIMED)
            self.tracker.comment(action.key, f"{RELEASED} {action.reason}.")
        except TicketGone:
            pass
        self._forget(action.key)

    def _do_retire(self, action: Action, now: float) -> None:
        self.launcher.stop(action.key)
        self._forget(action.key)

    def _forget(self, key: str) -> None:
        delete_record(self.state, key)
        inbox.drop(self.state, key)
        (self.state / "cursors" / f"{key}.json").unlink(missing_ok=True)

    def halt_now(self) -> list[Action]:
        actions = self._halted()
        self.apply(actions)
        return actions

    def reconcile(self) -> list[Action]:
        """One applied pass, unless another pass is still running."""
        self.state.mkdir(parents=True, exist_ok=True)
        with open(self.state / "reconcile.lock", "w") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return [Action("skip", "-", "another reconcile is running")]
            actions = self.plan()
            self.apply(actions)
            return actions + self.poll()


def load(path: str) -> Supervisor:
    cfg = load_config(path)
    sup = cfg["supervisor"]
    scope = Scope.from_config(cfg["scope"]) if "scope" in cfg else None
    return Supervisor(
        tracker=make_tracker(cfg["tracker"], scope.user if scope else ""),
        scope=scope,
        launcher=Launcher(cfg["launcher"]["start"], cfg["launcher"]["stop"], cfg["launcher"].get("restart")),
        state_dir=sup["state_dir"],
        control_dir=sup["control_dir"],
        max_tickets=sup["max_tickets"],
        lease_minutes=sup["lease_minutes"],
        max_restarts=sup["max_restarts"],
        max_failures=sup["max_failures"],
    )


def _set_halt(sv: Supervisor, on: bool, repo: str | None, ticket: str | None) -> None:
    halt = sv.halt()
    if repo:
        halt.repos = sorted(set(halt.repos) | {repo} if on else set(halt.repos) - {repo})
    elif ticket:
        halt.tickets = sorted(set(halt.tickets) | {ticket} if on else set(halt.tickets) - {ticket})
    else:
        halt.all = on
    sv.set_halt(halt)
    print(f"halt: {json.dumps(halt.__dict__)}")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Reconcile running agents against ticket state.")
    parser.add_argument("--config", default="factory.toml")
    sub = parser.add_subparsers(dest="cmd", required=True)
    rec = sub.add_parser("reconcile", help="print, or with --apply make, the changes")
    rec.add_argument("--apply", action="store_true")
    for name in ("halt", "resume"):
        p = sub.add_parser(name, help=f"{name} everything, or one repo or ticket")
        where = p.add_mutually_exclusive_group()
        where.add_argument("--repo")
        where.add_argument("--ticket")
    beat = sub.add_parser("heartbeat", help="record that a ticket's agent is alive")
    beat.add_argument("key")
    say = sub.add_parser("prompt", help="put a message in a ticket's inbox; its agent wakes on it")
    say.add_argument("key")
    say.add_argument("text")
    sub.add_parser("status", help="print the halt flag and running sessions")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    sv = load(args.config)
    actions: list[Action] = []
    if args.cmd == "heartbeat":
        sv.heartbeat(args.key)
    elif args.cmd == "prompt":
        sv.prompt(args.key, args.text)
    elif args.cmd == "status":
        print(json.dumps({"halt": sv.halt().__dict__, "running": sv.running()}, indent=2))
    elif args.cmd in ("halt", "resume"):
        _set_halt(sv, args.cmd == "halt", args.repo, args.ticket)
        if args.cmd == "halt":
            actions = sv.halt_now()
    else:
        if sv.scope:
            print(f"scope: {sv.scope.mode}, user {sv.scope.user}, projects {sorted(sv.scope.projects)}")
        actions = sv.reconcile() if args.apply else sv.plan() + sv.poll(apply=False)
    for a in actions:
        print(a)
    if args.cmd == "reconcile" and actions and not args.apply:
        print("dry run: pass --apply to make these changes")
    for e in sv.errors:
        print(f"error: {e}", file=sys.stderr)
    return 1 if sv.errors else 0


if __name__ == "__main__":
    sys.exit(main())
