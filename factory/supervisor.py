"""Reconcile running agents against ticket state, behind a persistent halt flag.

Stateless: each run reads the tracker, the session records and the halt
flag, works out what should change, and prints it. Only --apply makes the
changes. A systemd timer (or any scheduler) runs `reconcile --apply`.
Claimed tickets each get a lingering agent (factory.agent) that sleeps until
its inbox has events; max_tickets caps claims, max_agents caps awake agents.
Each run also polls the tracker for news on claimed tickets and puts it in
their inboxes: comments, edits to the ticket, failed CI runs and conflicts. It
learns how long each repo's CI takes and looks again when a run should be done.
A passed run wakes nobody; the supervisor labels the ticket itself.
Only tickets inside the configured scope are claimed: the ones a person picks
(claim), or with claim = "auto" the most urgent ones, without asking.

A person's own conversation can be tracked too (adopt). While they drive, the
ticket is polled but no agent is started, restarted or woken for it, until
handoff makes the factory the driver.

Halting stops the agents but keeps their tickets claimed, and resuming starts
them where they stopped. A claim is given up only when a person untracks the
ticket, releases it, or removes ai-claimed. Both read only local files, so they work while
the tracker is down. A
failure on one ticket is reported and never stops work on the others.
"""

import argparse
import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from factory import ci, inbox, limits
from factory.agent import DEFAULT_AGENT, FINISHED, NOBODY, parse_state
from factory.config import load_config
from factory.driver import FACTORY as THE_FACTORY
from factory.driver import PERSON, awake, is_draft, person_drives, take_back
from factory.services import make_tracker
from factory.store import (
    cleanup_path,
    delete_record,
    done_path,
    locked,
    log_event,
    read_record,
    update_record,
    write_atomic,
    write_record,
)
from factory.tracker import (
    CLAIMED,
    READY,
    UNRANKED,
    MergeRequest,
    Scope,
    ServiceError,
    Ticket,
    TicketGone,
    Tracker,
)

FACTORY = "[factory]"
OWN = "[factory"
CLAIM = f"{FACTORY} claim:"
RELEASED = f"{FACTORY} released:"
BACKED_OFF = f"{FACTORY} backed off:"
ATTENTION = "ai-task::needs-attention"
PASSED = "ai-task::passed"
ON_REVIEWERS = ("mr review", "mr comments", "merge")
EXTRA = ("mr", "where", "thread", "reviewer")
NO_CI_SECONDS = 3600
CI_RETRY_SECONDS = 600
POLL_OVERLAP_SECONDS = 600
TIMER_JITTER_SECONDS = 60
HANDOVER_SECONDS = 60
BY_PERSON = "a person released it"
LIST_SECONDS = 60
KEY = re.compile(r"[A-Za-z][\w-]*-[\w-]+")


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

    def why(self, key: str, repos: tuple[str, ...] | list[str]) -> str:
        """What halts this ticket, or an empty string."""
        if self.all:
            return "all tickets are halted"
        if key in self.tickets:
            return "halted"
        repo = next((r for r in repos if r in self.repos), None)
        return f"its repo {repo} is halted" if repo else ""

    def covers(self, key: str, repos: tuple[str, ...] | list[str]) -> bool:
        return bool(self.why(key, repos))


def read_halt(control_dir: Path) -> Halt:
    """The halt flag. A flag that can't be parsed halts everything."""
    try:
        return Halt(**json.loads((control_dir / "halt.json").read_text()))
    except FileNotFoundError:
        return Halt()
    except (ValueError, TypeError):
        return Halt(all=True)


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


def attention(state_dir: Path, key: str, record: dict, stale: bool, max_failures: int) -> tuple[str, str] | None:
    """(topic, sentence) for what a person must do about this ticket, if anything."""
    if stale:
        return "heartbeat", (f"The agent stopped responding and did not come back after {record['restarts']} "
                             "restarts. It still holds the ticket; a person needs to look at the machine, or "
                             "remove ai-claimed to free it.")
    if record.get("failures", 0) >= max_failures:
        return "failures", (f"The agent's last {record['failures']} runs failed ({record.get('last_error')}), so "
                            "it stopped retrying. Reply here once the cause is fixed.")
    if record.get("waiting", "").lower() in ON_REVIEWERS:
        return _with_reviewers(state_dir, key, record)
    if record.get("waiting"):
        return f"waiting:{record['waiting']}", f"Waiting on: {record['waiting']}. Reply here to continue."
    return None


def _with_reviewers(state_dir: Path, key: str, record: dict) -> tuple[str, str] | None:
    """What to tell people while the MRs are theirs to review."""
    if record.get("mrs") == "merged":
        return "merged", "Every MR is merged. Close the ticket, or reply here with what to do next, such as deploy."
    if record.get("mrs") == "closed":
        return "closed", "Every MR was closed without a merge. Reply here with what to change, or close the ticket."
    if record.get("ci") == "stuck":
        return "ci-stuck", "CI has run far longer than it usually takes. A person needs to look at it."
    if record.get("ci") == "canceled":
        return "ci-canceled", "CI was canceled, so nothing shows that the change passes. Run it again."
    clean = record.get("ci") in ("passed", "none") and not record.get("conflict")
    if record.get("mrs") == "open" and clean and not inbox.pending(state_dir, key):
        note = "CI passed" if record["ci"] == "passed" else "No CI ran"
        return "ready", f"{note} and the agent has nothing left to do. Ready for a person to review and merge."
    return None


class Supervisor:
    def __init__(self, tracker: Tracker, launcher: Launcher, state_dir: str | Path,
                 max_tickets: int = 5, lease_minutes: float = 15, scope: Scope | None = None,
                 max_restarts: int = 3, max_failures: int = 5, control_dir: str | Path | None = None,
                 poll_minutes: float = 0, conflict_minutes: float = 0, tickets_dir: str | Path = "tickets",
                 auto_claim: bool = True, limits: dict | None = None):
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
        self.poll_every = max(0, poll_minutes * 60 - TIMER_JITTER_SECONDS)
        self.conflict_every = max(0, conflict_minutes * 60 - TIMER_JITTER_SECONDS)
        self.tickets_dir = Path(tickets_dir)
        self.auto_claim = auto_claim
        self.limits = limits or {}
        self.up_next: list[Ticket] | None = None
        self.errors: list[str] = []
        self.problems: list[dict[str, str]] = []

    def halt(self) -> Halt:
        return read_halt(self.control)

    def set_halt(self, halt: Halt) -> None:
        write_atomic(self.control / "halt.json", json.dumps(halt.__dict__) + "\n")

    def running(self) -> dict[str, dict]:
        """Every tracked ticket's record. One that can't be read is left out, and reported."""
        return self._records()[0]

    def _records(self) -> tuple[dict[str, dict], list[str]]:
        """(the records, the tickets whose record can't be read)"""
        records, damaged = {}, []
        for path in sorted(self.sessions.glob("[!.]*.json")):
            try:
                records[path.stem] = read_record(self.state, path.stem)
            except (OSError, ValueError) as e:
                self._error(f"reading {path.stem}", e, path.stem)
                damaged.append(path.stem)
        return {key: record for key, record in records.items() if record}, damaged

    def heartbeat(self, key: str, now: float | None = None) -> None:
        update_record(self.state, key, lambda r: r.update(heartbeat=time.time() if now is None else now))

    def prompt(self, key: str, text: str) -> None:
        record = read_record(self.state, key)
        if not record:
            raise SystemExit(f"{key} has no lingering agent")
        if person_drives(record):
            raise SystemExit(f"a person is driving {key}; say it in that conversation, or hand it over first")
        inbox.enqueue(self.state, key, "user", text, author=self.scope.user if self.scope else "person",
                      from_person=True)
        log_event(self.state, "prompt", key)

    def _error(self, what: str, error: Exception, key: str = "") -> str:
        text = f"{what}: {type(error).__name__}: {error}"
        if text not in self.errors:
            self.errors.append(text)
            short = getattr(error, "short", f"{what[:1].upper()}{what[1:]} failed ({type(error).__name__})")
            self.problems.append({"key": key, "text": short, "service": getattr(error, "service", "")})
        return text

    def _halted(self) -> list[Action]:
        halt = self.halt()
        running, damaged = self._records()
        actions = [Action("interrupt", key, "halted; its record can't be read, so any halt may be meant for it")
                   for key in damaged if halt.all or halt.repos or key in halt.tickets]
        for key, r in running.items():
            if r.get("stopped") or not halt.covers(key, r.get("repos", [])):
                continue
            if not person_drives(r):
                if not r.get("halted"):
                    actions.append(Action("halt", key, "halted; the factory keeps the ticket"))
            elif awake(self.state, key):
                actions.append(Action("interrupt", key, "halted; ending the run the factory had started"))
        return actions

    def _lifted(self) -> list[Action]:
        halt = self.halt()
        return [Action("resume", key, "the halt was lifted") for key, r in self.running().items()
                if r.get("halted") and not r.get("stopped") and not person_drives(r)
                and not halt.covers(key, r.get("repos", []))]

    def _ended(self, key: str) -> Action | None:
        try:
            ticket = self.tracker.get(key)
        except TicketGone:
            return Action("stop", key, "the ticket no longer exists")
        except Exception as e:
            self._error(f"reading {key}", e, key)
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

    def _tend(self, key: str, record: dict, now: float) -> list[Action]:
        if person_drives(record):
            return [Action("clear", key, "a person is driving")] if record.get("asked") else []
        stale = now - record.get("heartbeat", 0) > self.lease
        restarts = self._restarts(record)
        if stale and restarts < self.max_restarts:
            return [Action("restart", key, f"no heartbeat; restart {restarts + 1} of {self.max_restarts}")]
        need = attention(self.state, key, record, stale, self.max_failures)
        if need and need[0] != record.get("asked"):
            return [Action("flag", key, need[1], need[0])]
        if not need and record.get("asked"):
            return [Action("clear", key, "nothing to tell a person now")]
        return []

    def plan(self, now: float | None = None) -> list[Action]:
        now = time.time() if now is None else now
        actions = self._halted() + self._lifted()
        handled = {a.key for a in actions}
        running, damaged = self._records()
        for key, record in running.items():
            if record.get("stopped"):
                actions.append(Action("release", key, record["stopped"]))
            elif key not in handled and not is_draft(key):
                ended = self._ended(key)
                if ended:
                    actions.append(ended)
                elif not record.get("halted"):
                    try:
                        actions += self._tend(key, record, now)
                    except (OSError, ValueError) as e:
                        self._error(f"tending {key}", e, key)
        freed = sum(1 for a in actions if a.kind in ("stop", "retire", "release")
                    and a.key in running and not person_drives(running[a.key]))
        return actions + self._plan_starts({*running, *damaged}, self._slots(running, damaged) + freed, now)

    def _slots(self, running: dict[str, dict], damaged: list[str]) -> int:
        return self.max_tickets - sum(not person_drives(r) for r in running.values()) - len(damaged)

    def _waiting(self, held: set[str], scope: Scope) -> list[Ticket]:
        """The ready tickets nobody has claimed, most urgent first."""
        return sorted((t for t in self.tracker.ready(scope) if t.key not in held and CLAIMED not in t.labels
                       and not t.has_status and scope.admits(t)), key=lambda t: t.rank)

    def _plan_starts(self, held: set[str], slots: int, now: float) -> list[Action]:
        if self.scope is None:
            return [Action("skip", "-", "no [scope] in config; starting nothing")]
        problem = self.scope.problem()
        if problem:
            return [Action("skip", "-", problem)]
        try:
            self.up_next = self._waiting(held, self.scope)
        except Exception as e:
            self._error("listing ready tickets", e)
            return []
        halt = self.halt()
        if not self.auto_claim or halt.all:
            return []
        actions = []
        for ticket in self.up_next:
            if slots <= 0:
                break
            if halt.covers(ticket.key, ticket.repos):
                continue
            try:
                blocked = self._blocked(ticket, self.scope.user, now, auto=True)
            except Exception as e:
                self._error(f"checking {ticket.key}", e, ticket.key)
                continue
            if blocked:
                actions.append(Action("skip", ticket.key, blocked))
                continue
            actions.append(Action("start", ticket.key, f"ai-ready, unclaimed, in scope ({self.scope.mode})"))
            slots -= 1
        return actions

    def _blocked(self, ticket: Ticket, user: str, now: float, auto: bool = False) -> str | None:
        comments = self.tracker.comments(ticket.key)
        turns = [c["text"] for c in comments if c["text"].startswith((CLAIM, RELEASED))]
        if auto and turns and turns[-1] == f"{RELEASED} {BY_PERSON}.":
            return "a person released it, so only a person claims it again"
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

    def poll(self, apply: bool = True, now: float | None = None) -> list[Action]:
        now = time.time() if now is None else now
        actions = []
        for key, record in self.running().items():
            if record.get("stopped") or is_draft(key):
                continue
            path = self.state / "watch" / f"{key}.json"
            try:
                watch = json.loads(path.read_text()) if path.exists() else {}
                if now < watch.get("next_poll", 0):
                    continue
                news, facts = self._news(key, record, watch, now, apply)
            except Exception as e:
                self._error(f"polling {key}", e, key)
                continue
            if news:
                actions.append(Action("deliver", key, f"{len(news)} new event(s)"))
            if apply:
                for n in news:
                    inbox.enqueue(self.state, key, n["kind"], n["text"], at=n["at"], author=n.get("author", "?"),
                                  from_person=self._trusts(n), **{k: n[k] for k in EXTRA if n.get(k)})
                self._save_facts(key, facts)
                write_atomic(path, json.dumps({**watch, "next_poll": now + self.poll_every}))
        return actions

    def _save_facts(self, key: str, facts: dict) -> None:
        update_record(self.state, key, lambda r: r.update(facts))

    def _trusts(self, event: dict) -> bool:
        return self.scope is not None and event.get("author") in self.scope.trusted

    def _news(self, key: str, record: dict, watch: dict, now: float, learn: bool) -> tuple[list[dict], dict]:
        """(what the agent should hear about, facts for the record). Updates watch in place."""
        ticket = self.tracker.get(key)
        since = max(record["started"], watch.get("since", record["started"]) - POLL_OVERLAP_SECONDS)
        found = self.tracker.changes(key, since)
        ignored = self.scope.ignore if self.scope else frozenset()
        news = [f for f in found if _event_id(f) not in watch.get("seen", []) and not f["text"].startswith(OWN)
                and f.get("author") not in ignored]
        if found:
            watch.update(since=max(f["at"] for f in found), seen=[_event_id(f) for f in found])
        digest = hashlib.sha256(ticket.text.encode()).hexdigest()
        if watch.setdefault("text", digest) != digest:
            watch["text"] = digest
            news.append({"kind": "ticket", "at": now, "text": "The ticket's text was edited. Fetch it and compare."})
        watch.update(url=ticket.url, title=ticket.title, status=ticket.status, priority=ticket.priority,
                     rank=ticket.rank)
        mrs = self.tracker.mrs(ticket)
        with_mr = {(mr.repo, mr.branch) for mr in mrs}
        watch["branches"] = {str(b): b.url for b in self.tracker.branches(ticket) if (b.repo, b.name) not in with_mr}
        old = watch.get("mrs", {})
        watch["mrs"] = {}
        for mr in mrs:
            seen = old.get(str(mr), {})
            if mr.state == "merged" and seen.get("state") == "open" and any(m.state == "open" for m in mrs):
                news.append({"kind": "merged", "at": now, "mr": str(mr), "text": f"{mr} was merged; others are open."})
            watch["mrs"][str(mr)], events = self._look(mr, seen, now, learn)
            news += events
        return news, self._facts(watch["mrs"])

    def _look(self, mr: MergeRequest, seen: dict, now: float, learn: bool) -> tuple[dict, list[dict]]:
        """One MR's CI and conflicts, each looked at only when it is due."""
        w = dict(seen)
        if w.get("sha") != mr.sha:
            w = {"sha": mr.sha, "since": now, "ci": "running", "next_ci": now, "conflict": False, "next_conflict": now}
        w.update(state=mr.state, url=mr.url)
        events: list[dict] = []
        if mr.state != "open":
            return w, events
        if now >= w["next_conflict"]:
            conflict = self.tracker.conflict(mr)
            if conflict is not None:
                w["next_conflict"] = now + self.conflict_every
                if conflict and not w["conflict"]:
                    events.append({"kind": "conflict", "at": now, "mr": str(mr),
                                   "text": f"{mr} conflicts with its target branch. Resolve it."})
                w["conflict"] = conflict
        if w["ci"] not in ("passed", "none") and now >= w["next_ci"]:
            events += self._look_at_ci(mr, w, now, learn)
        return w, events

    def _look_at_ci(self, mr: MergeRequest, w: dict, now: float, learn: bool) -> list[dict]:
        run = self.tracker.ci(mr)
        usual = ci.typical(self.state, mr.repo)
        if run is None:
            w["ci"] = "none" if now - w["since"] > NO_CI_SECONDS else "running"
            w["queued"] = True
            w["next_ci"] = now + CI_RETRY_SECONDS
            return []
        w.update(ci=run.status, queued=run.queued)
        if run.status == "running":
            w["ci"] = "stuck" if ci.stuck(now, run.started, usual) else "running"
            w["next_ci"] = now if run.queued else ci.next_look(now, run.started, usual)
            return []
        w["next_ci"] = now + max(usual or 0, CI_RETRY_SECONDS)
        if run.status == "passed" and learn and run.finished:
            ci.learn(self.state, mr.repo, run.finished - run.started)
        if run.status != "failed" or w.get("failed_run") == run.id:
            return []
        w["failed_run"] = run.id
        return [{"kind": "pipeline", "at": now, "mr": str(mr), "text": f"CI failed on {mr}: {run.detail}"}]

    def _facts(self, mrs: dict[str, dict]) -> dict:
        opened = [w for w in mrs.values() if w["state"] == "open"]
        states = {w["state"] for w in mrs.values()}
        order = ("running", "failed", "stuck", "canceled", "passed", "none")
        return {"mrs": "open" if opened else "merged" if "merged" in states else "closed" if states else None,
                "ci": next((s for s in order if any(w["ci"] == s for w in opened)), None),
                "conflict": any(w["conflict"] for w in opened)}

    def apply(self, actions: list[Action], now: float | None = None) -> None:
        now = time.time() if now is None else now
        for action in actions:
            if action.kind == "skip":
                continue
            try:
                done = getattr(self, f"_do_{action.kind}")(action, now)
            except Exception as e:
                reason = self._error(f"{action.kind} {action.key}", e, action.key)
                log_event(self.state, "error", action.key, reason=reason)
                continue
            if done is not False:
                log_event(self.state, action.kind, action.key, reason=action.reason, topic=action.topic)

    def _do_start(self, action: Action, now: float) -> bool:
        key = action.key
        if read_record(self.state, key):
            return False
        repos = self.tracker.get(key).repos
        if self.scope is None or self.halt().covers(key, repos) or not self._claim(key, self.scope, now):
            return False
        self.tracker.add_label(key, CLAIMED)
        write_record(self.state, key, {"key": key, "repos": list(repos), "started": now, "heartbeat": now})
        inbox.enqueue(self.state, key, "start", "Ticket claimed for you; start it.", at=now)
        self.launcher.start(key)
        if self.halt().covers(key, repos):
            self._do_halt(action, now)
        return True

    def _do_halt(self, action: Action, now: float) -> None:
        self.launcher.stop(action.key)
        update_record(self.state, action.key, lambda r: r.update(halted=True))

    def _do_resume(self, action: Action, now: float) -> bool:
        lifted = False

        def lift(r: dict) -> None:
            nonlocal lifted
            lifted = bool(r.pop("halted", None))
            if lifted:
                r["heartbeat"] = now

        update_record(self.state, action.key, lift)
        if lifted:
            try:
                self.launcher.start(action.key)
            except (OSError, subprocess.CalledProcessError):
                update_record(self.state, action.key, lambda r: r.update(halted=True))
                raise
        return lifted

    def _do_restart(self, action: Action, now: float) -> None:
        update_record(self.state, action.key,
                      lambda r: r.update(restarts=self._restarts(r) + 1, restarted=now, heartbeat=now))
        self.launcher.restart(action.key)

    def _do_flag(self, action: Action, now: float) -> None:
        self.tracker.add_label(action.key, PASSED if action.topic == "ready" else ATTENTION)
        self.tracker.comment(action.key, f"{FACTORY} {action.reason}")
        update_record(self.state, action.key, lambda r: r.update(asked=action.topic))

    def _do_clear(self, action: Action, now: float) -> None:
        for label in (ATTENTION, PASSED):
            self.tracker.remove_label(action.key, label)
        update_record(self.state, action.key, lambda r: r.pop("asked", None))

    def _stop_agent(self, key: str) -> None:
        record = read_record(self.state, key)
        if not person_drives(record) or record.get("taken_back"):
            self.launcher.stop(key)

    def _do_interrupt(self, action: Action, now: float) -> None:
        self.launcher.stop(action.key)

    def _do_stop(self, action: Action, now: float) -> None:
        self._stop_agent(action.key)
        update_record(self.state, action.key, lambda r: r.update(stopped=action.reason))
        self._do_release(action, now)

    def _do_release(self, action: Action, now: float) -> None:
        try:
            for label in (ATTENTION, PASSED, CLAIMED) if action.reason == BY_PERSON else (CLAIMED,):
                self.tracker.remove_label(action.key, label)
            self.tracker.comment(action.key, f"{RELEASED} {action.reason}.")
        except TicketGone:
            pass
        self._forget(action.key)

    def _do_retire(self, action: Action, now: float) -> None:
        self._stop_agent(action.key)
        self._leave_cleanup(action.key, action.reason, now)
        self._forget(action.key)

    def _leave_cleanup(self, key: str, reason: str, now: float) -> None:
        """Keep what the board needs to list what a finished ticket left behind."""
        path = self.state / "watch" / f"{key}.json"
        try:
            watch = json.loads(path.read_text()) if path.exists() else {}
        except ValueError as e:
            self._error(f"listing what {key} left behind", e, key)
            watch = {}
        record = read_record(self.state, key)
        task = json.dumps({
            "at": now, "reason": reason, "url": watch.get("url", ""), "title": watch.get("title", ""),
            "priority": watch.get("priority", ""), "rank": watch.get("rank", UNRANKED),
            "repos": record.get("repos", []), "branch": record.get("branch") or f"ai/{key}",
            "mrs": {name: mr.get("url", "") for name, mr in watch.get("mrs", {}).items()}})
        write_atomic(done_path(self.state, key), task)
        write_atomic(cleanup_path(self.state, key), task)

    def cleaned(self, key: str) -> None:
        try:
            cleanup_path(self.state, key).unlink()
        except FileNotFoundError:
            raise SystemExit(f"{key} has no cleanup task") from None
        log_event(self.state, "cleaned", key)

    def _forget(self, key: str) -> None:
        delete_record(self.state, key)
        inbox.drop(self.state, key)
        (self.state / "watch" / f"{key}.json").unlink(missing_ok=True)

    def _refuse_if_held(self, ticket: Ticket, user: str) -> None:
        last, owner = _owners(self.tracker.comments(ticket.key))
        if ticket.closed:
            raise SystemExit(f"{ticket.key} is closed")
        if ticket.assignee not in (None, user):
            raise SystemExit(f"{ticket.key} is assigned to {ticket.assignee}")
        if CLAIMED in ticket.labels and owner != user and (owner or ticket.assignee != user):
            raise SystemExit(f"{ticket.key} is claimed by {owner or 'someone else'}")
        if last not in (None, user) and self.tracker.has_ai_work(ticket):
            raise SystemExit(f"{last} already has an ai/{ticket.key} branch or MR")

    def _hold(self, key: str, now: float) -> Ticket:
        if self.scope is None or not self.scope.user:
            raise SystemExit("set [scope] user in the config first")
        ticket = self.tracker.get(key)
        self._refuse_if_held(ticket, self.scope.user)
        if CLAIMED not in ticket.labels:
            if not self._claim(key, self.scope, now):
                raise SystemExit(f"{key} was claimed by someone else just now")
            self.tracker.add_label(key, CLAIMED)
        return ticket

    def adopt(self, key: str, repos: list[str], session: str | None = None, branch: str | None = None,
              requested: bool = False, draft: str | None = None, now: float | None = None) -> None:
        """Track a person's own conversation. Given a draft, move its record and folder to the ticket."""
        now = time.time() if now is None else now
        if not KEY.fullmatch(key):
            raise SystemExit(f"{key!r} is not a ticket key")
        with locked(self.state / "reconcile.lock"):
            old = read_record(self.state, draft or key)
            if draft and (not is_draft(draft) or is_draft(key) or not old):
                raise SystemExit(f"{draft} is not a tracked draft that can become {key}")
            if draft and (read_record(self.state, key) or (self.tickets_dir / key).exists()):
                raise SystemExit(f"{key} is already tracked, or {self.tickets_dir / key} already exists")
            if old and not person_drives(old):
                raise SystemExit(f"the factory is driving {key}; take it back first")
            named = () if is_draft(key) else self._hold(key, now).repos
            record = {"started": now, **old, "key": key, "driver": PERSON, "heartbeat": now,
                      "repos": repos or list(named) or old.get("repos", []), "branch": branch or old.get("branch"),
                      "requested": requested or bool(old.get("requested") and session in (None, old.get("chat")))}
            if session:
                record["chat"] = session
            write_record(self.state, key, record)
            if draft:
                if (self.tickets_dir / draft).exists():
                    (self.tickets_dir / draft).rename(self.tickets_dir / key)
                self._forget(draft)
            log_event(self.state, "adopt", key, draft=draft)

    def _next_event(self, key: str) -> tuple[tuple[str, str] | None, str | None]:
        """(the event that starts the factory's first run, what the ticket waits on), from STATE.md."""
        path = self.tickets_dir / key / "STATE.md"
        if not path.exists():
            raise SystemExit(f"write {path} first, so the factory knows where the work stands")
        fields = parse_state(path.read_text())
        waiting, following = fields.get("waiting on", ""), fields.get("next", "")
        if waiting.lower() not in NOBODY:
            return None, waiting
        if following.lower() == "review":
            return ("review", "The MR is open; review it."), None
        if following.lower() in FINISHED:
            return None, None
        return ("continue", f"A person handed this over. Next: {following}"), None

    def _refuse_handoff(self, key: str, record: dict, confirmed: bool) -> Ticket:
        if not person_drives(record):
            raise SystemExit(f"{key} is not a conversation a person is driving")
        if is_draft(key):
            raise SystemExit(f"{key} has no ticket yet; make one, then adopt it with --from {key}")
        ticket = self.tracker.get(key)
        if self.halt().covers(key, [*ticket.repos, *record.get("repos", [])]):
            raise SystemExit(f"{key} is halted")
        if ticket.closed or CLAIMED not in ticket.labels:
            raise SystemExit(f"{key} is closed, or no longer claimed")
        if self.scope is None or self.scope.problem() or not self.scope.admits(ticket):
            raise SystemExit(f"{key} is outside the factory's scope: check its project, repos and assignee")
        asked_for = record.get("requested") and not record.get("taken_back")
        if not confirmed and not (asked_for and any(mr.state == "open" for mr in self.tracker.mrs(ticket))):
            raise SystemExit(f"ask the person whether to hand {key} over; after their yes, add --confirmed")
        return ticket

    def handoff(self, key: str, confirmed: bool = False, now: float | None = None) -> None:
        """Make the factory the driver. Without the person's yes, only for a ticket they asked for with an open MR."""
        now = time.time() if now is None else now
        with locked(self.state / "reconcile.lock"):
            record = read_record(self.state, key)
            ticket = self._refuse_handoff(key, record, confirmed)
            event, waiting = self._next_event(key)

            def change(r: dict) -> None:
                for name in ("taken_back", "failures", "last_error", "auto_wakes", "restarts", "restarted", "waiting",
                             "halted"):
                    r.pop(name, None)
                r.update(driver=THE_FACTORY, repos=list(ticket.repos), heartbeat=now, retry_at=now + HANDOVER_SECONDS)
                if waiting:
                    r["waiting"] = waiting
                if r.get("chat"):
                    r["sessions"] = {**r.get("sessions", {}), "work": r["chat"]}

            update_record(self.state, key, change)
            try:
                self.launcher.start(key)
            except (OSError, subprocess.CalledProcessError) as e:
                write_record(self.state, key, record)
                raise SystemExit(f"could not start the agent for {key}, so you are still driving: {e}") from e
            inbox.drop_own(self.state, key)
            if event:
                inbox.enqueue(self.state, key, *event, at=now)
            log_event(self.state, "handoff", key, confirmed=confirmed)

    def news(self, key: str) -> list[dict]:
        """Give the person's conversation the news that arrived while they drive, once."""
        if not person_drives(read_record(self.state, key)):
            raise SystemExit(f"{key} is not a conversation a person is driving")
        waiting = inbox.pending(self.state, key)
        inbox.ack([path for path, _ in waiting])
        return [event for _, event in waiting]

    def untrack(self, key: str) -> None:
        with locked(self.state / "reconcile.lock"):
            if not person_drives(read_record(self.state, key)):
                raise SystemExit(f"{key} is not a conversation a person is driving")
            if is_draft(key):
                self._forget(key)
            else:
                self._do_stop(Action("stop", key, "the person stopped tracking it"), time.time())
            log_event(self.state, "untrack", key)

    def _refuse_claim(self, key: str, scope: Scope, now: float) -> None:
        running, damaged = self._records()
        if key in running or key in damaged:
            raise SystemExit(f"{key} is already tracked")
        if self._slots(running, damaged) <= 0:
            raise SystemExit(f"the factory already holds {self.max_tickets} ticket(s), its max_tickets")
        try:
            ticket = self.tracker.get(key)
        except TicketGone:
            raise SystemExit(f"{key} does not exist") from None
        if CLAIMED in ticket.labels:
            raise SystemExit(f"{_owners(self.tracker.comments(key))[1] or 'someone else'} already claimed {key}")
        if ticket.closed or READY not in ticket.labels or ticket.has_status:
            raise SystemExit(f"{key} is not up next any more: it is closed, being worked on, or no longer {READY}")
        if not scope.admits(ticket):
            raise SystemExit(f"{key} is outside the factory's scope: check its project, repos and assignee")
        halted = self.halt().why(key, ticket.repos)
        if halted:
            raise SystemExit(f"{key} can't start: {halted}")
        blocked = self._blocked(ticket, scope.user, now)
        if blocked:
            raise SystemExit(f"{key} can't be claimed: {blocked}")

    def claim(self, key: str, now: float | None = None) -> None:
        """Claim a ready ticket that a person picked, and start its agent."""
        now = time.time() if now is None else now
        problem = self.scope.problem() if self.scope else "no [scope] in config"
        if self.scope is None or problem:
            raise SystemExit(problem)
        with locked(self.state / "reconcile.lock"):
            self._refuse_claim(key, self.scope, now)
            self.apply([Action("start", key, "a person picked it")], now)
            if not read_record(self.state, key):
                raise SystemExit("; ".join(self.errors) or f"{key} was claimed by someone else just now")

    def _do_drop(self, action: Action, now: float) -> None:
        self.launcher.stop(action.key)
        self._do_release(action, now)

    def release(self, key: str) -> None:
        """Give a ticket up because a person said so: end its agent, take its labels off and say so on the ticket."""
        with locked(self.state / "reconcile.lock"):
            try:
                record, kind = read_record(self.state, key), "stop"
            except ValueError:
                record, kind = {"damaged": True}, "drop"
            if not record or is_draft(key):
                raise SystemExit(f"the factory holds no claim on {key}")
            self.apply([Action(kind, key, BY_PERSON)])
            if self.errors and (kind == "drop" or not read_record(self.state, key).get("stopped")):
                raise SystemExit("; ".join(self.errors))

    def _save_health(self, now: float) -> None:
        """Keep this pass's problems, each with the time of the first pass in a row that had it."""
        path = self.state / "health.json"
        try:
            before = {(p["key"], p["text"]): p["since"] for p in json.loads(path.read_text())["problems"]}
        except (OSError, ValueError, KeyError, TypeError):
            before = {}
        write_atomic(path, json.dumps({"at": now, "problems": [
            {**p, "since": before.get((p["key"], p["text"]), now)} for p in self.problems]}))

    def _save_up_next(self, now: float) -> None:
        if self.up_next is not None:
            write_atomic(self.state / "up-next.json", json.dumps({"at": now, "auto": self.auto_claim, "tickets": [
                {"key": t.key, "title": t.title, "priority": t.priority, "rank": t.rank, "status": t.status,
                 "url": t.url, "repos": t.repos, "created": t.created} for t in self.up_next]}))

    def refresh_up_next(self, older_than: float) -> None:
        """List the ready tickets again, unless the saved list is no older than this many seconds."""
        problem = self.scope.problem() if self.scope else "no [scope] in config"
        if self.scope is None or problem:
            raise SystemExit(problem)
        with locked(self.state / "reconcile.lock"):
            try:
                saved = json.loads((self.state / "up-next.json").read_text())["at"]
            except (OSError, ValueError, KeyError):
                saved = 0
            if time.time() - saved > older_than:
                self.up_next = self._waiting({p.stem for p in (self.state / "sessions").glob("*.json")}, self.scope)
                self._save_up_next(time.time())

    def _save_for_board(self, now: float) -> None:
        """What the board shows above its columns. When an answer doesn't come, the last one stays, with its age."""
        self._save_up_next(now)
        if self.limits.get("command"):
            try:
                found = limits.ask(self.limits["command"], self.limits.get("models", {}))
                write_atomic(self.state / "limits.json", json.dumps({"at": now, "models": found}))
            except (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError, AttributeError) as e:
                self._error("asking the provider for its limits", e)

    def follow_halt(self) -> list[Action]:
        """Stop and start agents to match the halt flag, without waiting for the next pass."""
        actions = self._halted() + self._lifted()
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
            self.errors, self.problems = [], []
            actions = self.plan()
            self.apply(actions)
            self._save_for_board(time.time())
            actions += self.poll()
            self._save_health(time.time())
            return actions


def load(path: str) -> Supervisor:
    cfg = load_config(path)
    sup = cfg["supervisor"]
    if sup["claim"] not in ("pick", "auto"):
        raise SystemExit("[supervisor] claim must be pick or auto")
    scope = Scope.from_config(cfg["scope"]) if "scope" in cfg else None
    return Supervisor(
        tracker=make_tracker(cfg, scope.user if scope else ""),
        scope=scope,
        launcher=Launcher(cfg["launcher"]["start"], cfg["launcher"]["stop"], cfg["launcher"].get("restart")),
        state_dir=sup["state_dir"],
        control_dir=sup["control_dir"],
        max_tickets=sup["max_tickets"],
        lease_minutes=sup["lease_minutes"],
        max_restarts=sup["max_restarts"],
        max_failures=sup["max_failures"],
        poll_minutes=sup["poll_minutes"],
        conflict_minutes=sup["conflict_minutes"],
        auto_claim=sup["claim"] == "auto",
        limits=cfg.get("limits"),
        tickets_dir=cfg.get("agent", {}).get("tickets_dir", DEFAULT_AGENT["tickets_dir"]),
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


def _add_conversation_commands(sub: argparse._SubParsersAction) -> None:
    own = sub.add_parser("adopt", help="track a conversation a person started")
    own.add_argument("key", help="the ticket, or DRAFT-<name> when there is none yet")
    own.add_argument("--repo", action="append", default=[], help="a repo it touches; repeat for more")
    own.add_argument("--branch")
    own.add_argument("--session", default=os.environ.get("CLAUDE_CODE_SESSION_ID"), help="the conversation's ID")
    own.add_argument("--requested", action="store_true", help="the person asked for this ticket in this conversation")
    own.add_argument("--from", dest="draft", metavar="DRAFT", help="the draft this ticket was made from")
    over = sub.add_parser("handoff", help="make the factory the driver of a tracked conversation's ticket")
    over.add_argument("key")
    over.add_argument("--confirmed", action="store_true", help="the person said yes in the chat")
    back = sub.add_parser("takeback", help="make the person the driver again")
    back.add_argument("key")
    back.add_argument("--wait", action="store_true", help="return only when the factory's current run has ended")
    for name, what in (("news", "print and clear the news on a ticket a person drives"),
                       ("untrack", "stop tracking a person's conversation, and release its ticket")):
        sub.add_parser(name, help=what).add_argument("key")


def _conversation(sv: Supervisor, args: argparse.Namespace) -> None:
    if args.cmd == "adopt":
        sv.adopt(args.key, args.repo, args.session, args.branch, args.requested, args.draft)
        print(f"tracking {args.key}; the person is driving")
        if not args.session:
            print("no conversation ID: after a handover the factory rebuilds from STATE.md and handoff.json")
    elif args.cmd == "handoff":
        sv.handoff(args.key, args.confirmed)
        print(f"the factory is driving {args.key}; stop working on it here")
    elif args.cmd == "takeback":
        take_back(sv.state, args.key)
        run = awake(sv.state, args.key, args.wait)
        print(f"the person is driving {args.key}" + (f"; the factory's {run['role']} run is not over" if run else ""))
    elif args.cmd == "news":
        for event in sv.news(args.key):
            print(json.dumps(event))
    else:
        sv.untrack(args.key)
        print(f"{args.key} is no longer tracked")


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
    sub.add_parser("cleaned", help="mark a closed ticket's cleanup as done").add_argument("key")
    sub.add_parser("release", help="give a claimed ticket up, and say so on it").add_argument("key")
    sub.add_parser("claim", help="claim a ready ticket and start its agent").add_argument("key")
    again = sub.add_parser("ready", help="list the ready tickets again for the board, if its list is over a minute old")
    again.add_argument("--now", action="store_true", help="however old the list is")
    beat = sub.add_parser("heartbeat", help="record that a ticket's agent is alive")
    beat.add_argument("key")
    say = sub.add_parser("prompt", help="put a message in a ticket's inbox; its agent wakes on it")
    say.add_argument("key")
    say.add_argument("text")
    _add_conversation_commands(sub)
    sub.add_parser("status", help="print the halt flag and running sessions")
    return parser


def main(argv: list[str] | None = None) -> int:
    try:
        return _run(_parser().parse_args(argv))
    except ServiceError as e:
        raise SystemExit(e.short) from e


def _run(args: argparse.Namespace) -> int:
    sv = load(args.config)
    actions: list[Action] = []
    if args.cmd == "heartbeat":
        sv.heartbeat(args.key)
    elif args.cmd in ("adopt", "handoff", "takeback", "news", "untrack"):
        _conversation(sv, args)
    elif args.cmd == "cleaned":
        sv.cleaned(args.key)
        print(f"{args.key} is cleaned up")
    elif args.cmd == "release":
        sv.release(args.key)
        print(f"released {args.key}")
    elif args.cmd == "claim":
        sv.claim(args.key)
        print(f"claimed {args.key}")
    elif args.cmd == "ready":
        sv.refresh_up_next(0 if args.now else LIST_SECONDS)
        print("the list of ready tickets is up to date")
    elif args.cmd == "prompt":
        sv.prompt(args.key, args.text)
    elif args.cmd == "status":
        print(json.dumps({"halt": sv.halt().__dict__, "running": sv.running(),
                          "typical_ci_minutes": ci.typical_minutes(sv.state)}, indent=2))
    elif args.cmd in ("halt", "resume"):
        _set_halt(sv, args.cmd == "halt", args.repo, args.ticket)
        actions = sv.follow_halt()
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
