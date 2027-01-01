"""Reconcile running agents against ticket state, behind a persistent halt flag.

Stateless: each run reads the tracker, the session records and the halt
flag, works out what should change, and prints it. Only --apply makes the
changes. A systemd timer (or any scheduler) runs `reconcile --apply`.
Claimed tickets each get a lingering agent (factory.agent) that sleeps until
its inbox has events; max_tickets caps claims, max_agents and
max_per_model cap awake agents.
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

This module plans a pass and holds the commands. Its parts are claims, lifecycle
(making the changes), watcher (news from the tracker), conversations (a person's
own) and reports (for the board).
"""

import argparse
import json
import os
import sys
import time
import tomllib
from collections.abc import Mapping
from dataclasses import asdict
from functools import partial
from pathlib import Path

from factory import (
    catalog,
    ci,
    cleanup,
    complete,
    environments,
    features,
    inbox,
    investigate,
    kit_changes,
    lesson_code,
    lessons,
    line_up,
    mirror,
    mr_models,
    naps,
    new_ticket,
    ops,
    overnight,
    plans,
    ready,
    recurring,
    review_posts,
    suggestions,
    teaching,
    trouble,
    unread,
)
from factory.agent import DEFAULT_AGENT
from factory.attention import ON_REVIEWERS, attention, nothing_left
from factory.claims import BY_PERSON, UNLABELLED, Claims
from factory.config import DEFAULTS, SYSTEMD_CONTROL, load_config
from factory.conversations import Conversations
from factory.driver import awake, is_draft, person_drives, take_back
from factory.lifecycle import Launcher, Lifecycle
from factory.reports import Reports
from factory.services import (
    branch_only,
    branch_only_note,
    label_set,
    make_tracker,
    target_lists,
    target_of,
    targets,
    ticket_of,
)
from factory.shared import Action, Shared
from factory.store import (
    MERGED,
    MERGED_OPEN,
    Halt,
    Problem,
    cleaned_up,
    halting,
    keep_label_set,
    log_event,
    mirror_path,
    one_pass,
    read_cleanup,
    read_halt,
    read_record,
    read_up_next,
    to_clean_up,
    tracked,
    update_record,
    write_halt,
)
from factory.tracker import CLAIMED, REAL, Budget, Scope, ServiceError, TicketGone, Tracker
from factory.watcher import Watcher

LIST_SECONDS = 60
BUSY = "another reconcile is running"
STARTS = ("claim", "lineup", "new", "plan", "recur", "handoff")
STARTING = ("start", "resume", "restart", "wrap")
WRAP_SECONDS = 4 * 3600


class HeldLauncher(Launcher):
    """Stops agents and starts none."""

    def __init__(self, launcher: Launcher):
        self.launcher = launcher

    def start(self, key: str) -> None:
        pass

    def stop(self, key: str) -> None:
        self.launcher.stop(key)


class Supervisor(Shared):
    """Plans each pass and answers a person's commands. The work itself is in the parts."""

    def __init__(
        self,
        tracker: Tracker,
        launcher: Launcher,
        state_dir: str | Path,
        max_tickets: int = 5,
        lease_minutes: float = 15,
        scope: Scope | None = None,
        max_restarts: int = 3,
        max_failures: int = 5,
        control_dir: str | Path | None = None,
        poll_minutes: float = 0,
        conflict_minutes: float = 0,
        tickets_dir: str | Path = "tickets",
        auto_claim: bool = True,
        limits: dict | None = None,
        finish_merged: bool = False,
        targets: Mapping[str, str] | None = None,
        lesson_hours: int = 0,
    ):
        super().__init__(tracker, state_dir, control_dir, scope)
        self.finish_merged = finish_merged
        self.lesson_hours = lesson_hours
        self.targets = targets or {}
        self.lease = lease_minutes * 60
        self.max_restarts = max_restarts
        self.max_failures = max_failures
        self.limits = limits or {}
        self.claims = Claims(self, max_tickets, self.lease, auto_claim)
        self.lifecycle = Lifecycle(self, launcher, self.claims, self.lease)
        self.watcher = Watcher(self, poll_minutes, conflict_minutes)
        self.tickets_dir = Path(tickets_dir)
        self.conversations = Conversations(self, self.claims, self.lifecycle, tickets_dir)
        self.reports = Reports(self, self.claims)
        self.elsewhere = complete.Finder(self)
        self.recurring = recurring.Desk(
            self.state,
            self.control,
            scope or Scope.from_config(None),
            tracker,
            self.claim,
            partial(suggestions.made, self.control, tracker),
        )
        self.launcher = launcher
        self.carried: list[tuple[str, Budget]] = []
        self.held = ""
        self.apply = self.lifecycle.apply
        self.poll = self.watcher.poll

    def set_halt(self, halt: Halt) -> None:
        write_halt(self.control, halt)

    def heartbeat(self, key: str, now: float | None = None) -> None:
        update_record(self.state, key, lambda r: r.update(heartbeat=time.time() if now is None else now))

    def prompt(self, key: str, text: str) -> None:
        record = read_record(self.state, key)
        if not record:
            raise SystemExit(f"{key} has no lingering agent")
        if person_drives(record):
            raise SystemExit(f"a person is driving {key}; say it in that conversation, or hand it over first")
        inbox.enqueue(
            self.state, key, "user", text, author=self.scope.user if self.scope else "person", from_person=True
        )
        log_event(self.state, "prompt", key)

    def _halted(self) -> list[Action]:
        halt = self.halt()
        running, damaged = self.records()
        actions = [
            Action("interrupt", key, "halted; its record can't be read, so any halt may be meant for it")
            for key in damaged
            if halt.all or halt.repos or key in halt.tickets
        ]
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
        return [
            Action("resume", key, "the halt was lifted")
            for key, r in self.running().items()
            if r.get("halted")
            and not r.get("stopped")
            and not person_drives(r)
            and not halt.covers(key, r.get("repos", []))
        ]

    def _all_merged(self, key: str, record: dict) -> bool:
        """Whether an open ticket has nothing left to merge, so that its agent can finish."""
        if not self.finish_merged or person_drives(record) or record.get("halted"):
            return False
        return nothing_left(self.state, key, record)

    def _wrap_up(self, key: str, record: dict, now: float, reason: str) -> Action | None:
        """A merged ticket's agent runs once more. The ticket is retired after that, and after what it asks for."""
        runs = record.get("sessions", {}).get("work") and not person_drives(record) and not record.get("halted")
        if runs and "wrapping" not in record:
            return Action("wrap", key, "merged; its agent says what to clean up")
        if runs and record.get("wrapped"):
            asks = record.get("waiting", "").lower()
            if asks and asks not in ON_REVIEWERS:
                return None
        elif runs and record.get("failures", 0) < self.max_failures and now - record["wrapping"] < WRAP_SECONDS:
            return None
        return Action("retire", key, reason)

    def _ended(self, key: str, record: dict, now: float) -> Action | None:
        try:
            ticket = self.tracker.get(key)
        except TicketGone:
            return Action("stop", key, "the ticket no longer exists")
        except Exception as e:
            self.error(f"reading {key}", e, key)
            known = record.get("unread")
            record["unread"] = True
            return None if known else Action("unread", key, "the ticket couldn't be read")
        if ticket.closed and ticket.merged:
            return self._wrap_up(key, record, now, MERGED)
        if ticket.closed and not ticket.open_mr:
            return Action("retire", key, "closed without a merge")
        if CLAIMED not in ticket.labels:
            return Action("stop", key, UNLABELLED)
        if not ticket.closed and self._all_merged(key, record):
            news = inbox.pending(self.state, key) and ("wrapping" not in record or record.get("wrapped"))
            return None if news else self._wrap_up(key, record, now, MERGED_OPEN)
        return None

    def _tend(self, key: str, record: dict, now: float) -> list[Action]:
        if person_drives(record):
            return [Action("clear", key, "a person is driving")] if record.get("asked") else []
        beat = record.get("heartbeat", 0)
        stale = now - beat > self.lease and now - beat - naps.slept(self.state, beat, now) > self.lease
        restarts = self.lifecycle.restarts(record)
        if stale and restarts < self.max_restarts:
            return [Action("restart", key, f"no heartbeat; restart {restarts + 1} of {self.max_restarts}")]
        need = attention(self.state, key, record, stale, self.max_failures)
        if need and need[0] == "merged" and self._all_merged(key, record):
            return []
        if need and need[0] != record.get("asked"):
            return [Action("flag", key, need[1], need[0])]
        done = record.get("asked") == "ready" and "wrapping" in record
        stale_facts = record.get("ci") == "unknown" or record.get("unread")
        done = done or bool(record.get("asked") in ("merged", "closed") and stale_facts)
        if not need and record.get("asked") and not done:
            return [Action("clear", key, "nothing to tell a person now")]
        return []

    def _plan_one(self, key: str, record: dict, now: float) -> list[Action]:
        if record.get("stopped"):
            return [Action("release", key, record["stopped"])]
        if is_draft(key):
            return []
        ended = self._ended(key, record, now)
        if ended and ended.kind != "unread":
            return [ended]
        found = [ended] if ended else []
        if record.get("halted"):
            return found
        try:
            return found + self._tend(key, record, now)
        except (OSError, ValueError) as e:
            self.error(f"tending {key}", e, key)
            return found

    def post_reviews(self, only: str = "") -> None:
        """Put each finished review on its MRs. A halted ticket's waits."""
        halt = self.halt()
        for key, record in self.running().items():
            if only not in ("", key) or "review" not in record or record.get("stopped"):
                continue
            if record.get("halted") or halt.covers(key, record.get("repos", [])):
                continue
            try:
                review_posts.post(self.state, key, self.tracker)
            except Exception as e:
                self.error(f"posting the review of {key}", e, key)

    def tell_models(self) -> None:
        """Say on each open MR which model did which step. A halted ticket's wait."""
        halt = self.halt()
        for key, record in self.running().items():
            held = record.get("stopped") or record.get("halted") or halt.covers(key, record.get("repos", []))
            if held or not record.get("worked"):
                continue
            try:
                mr_models.tell(self.state, key, self.tracker)
            except Exception as e:
                self.error(f"saying on the MRs of {key} which models worked", e, key)

    def plan(self, now: float | None = None) -> list[Action]:
        now = time.time() if now is None else now
        actions = self._halted() + self._lifted()
        handled = {a.key for a in actions}
        running, damaged = self.records()
        for key, record in running.items():
            if record.get("stopped") or key not in handled:
                actions += self._plan_one(key, record, now)
        freed = sum(
            1
            for a in actions
            if a.kind in ("stop", "retire", "release") and a.key in running and not person_drives(running[a.key])
        )
        if self.held:
            return [*self._allowed(actions), Action("skip", "-", self.held)]
        return actions + self.claims.starts({*running, *damaged}, self.claims.slots(running, damaged) + freed, now)

    def _allowed(self, actions: list[Action]) -> list[Action]:
        """While a setting is missing or wrong, what would start an agent waits."""
        return [a for a in actions if not (self.held and a.kind in STARTING)]

    def claim(self, key: str, now: float | None = None) -> None:
        """Claim a ready ticket that a person picked, and start its agent."""
        if self.held:
            raise SystemExit(self.held)
        now = time.time() if now is None else now
        problem = self.scope.problem() if self.scope else "no [scope] in config"
        if self.scope is None or problem:
            raise SystemExit(problem)
        with one_pass(self.state):
            self.claims.refuse(key, self.scope, now)
            self.apply([Action("start", key, "a person picked it")], now)
            if not read_record(self.state, key):
                raise SystemExit("; ".join(self.errors) or f"{key} was claimed by someone else just now")

    def release(self, key: str) -> None:
        """Give a ticket up because a person said so: end its agent, take its labels off and say so on the ticket."""
        with one_pass(self.state):
            line_up.drop(self.control, key)
            try:
                record, kind = read_record(self.state, key), "stop"
            except ValueError:
                record, kind = {"damaged": True}, "drop"
            if not record or is_draft(key):
                raise SystemExit(f"the factory holds no claim on {key}")
            self.apply([Action(kind, key, BY_PERSON)])
            if self.errors and self._kept(key):
                raise SystemExit("; ".join(self.errors))

    def _kept(self, key: str) -> bool:
        """Whether a release left the ticket held, and no later pass will finish it."""
        try:
            record = read_record(self.state, key)
        except ValueError:
            return True
        return bool(record) and not record.get("stopped")

    def cleaned(self, key: str) -> None:
        if not cleaned_up(self.state, key):
            raise SystemExit(f"{key} has no cleanup task")
        log_event(self.state, "cleaned", key)

    def cleanup(self, key: str) -> cleanup.Result:
        """Delete what a closed ticket left, as far as that is safe. The card stays while something is left."""
        with one_pass(self.state):
            if key not in to_clean_up(self.state):
                raise SystemExit(f"{key} has no cleanup task")
            if read_record(self.state, key) or awake(self.state, key):
                raise SystemExit(f"{key} is still tracked, or has an agent running")
            task = read_cleanup(self.state, key)
            try:
                if task["reason"] != MERGED_OPEN and not self.tracker.get(key).closed:
                    raise SystemExit(f"{key} is open again")
            except TicketGone:
                pass
            result = cleanup.clean_up(self.tickets_dir, self.state, task, self.tracker, self.targets)
            log_event(self.state, "cleanup", key, deleted=result.deleted, kept=result.kept)
            if not result.kept and not task.get("todo"):
                cleaned_up(self.state, key)
            return result

    def tidy(self) -> None:
        """Run Clean Up once for each merged ticket. The card of one it couldn't finish waits for a person."""
        for key in to_clean_up(self.state):
            try:
                task = read_cleanup(self.state, key)
                if task["reason"] in (MERGED, MERGED_OPEN) and "kept" not in task:
                    self.cleanup(key)
            except SystemExit:
                continue
            except Exception as e:
                self.error(f"cleaning up after {key}", e, key)

    def refresh_up_next(self, older_than: float) -> None:
        """List the ready tickets again, unless the saved list is no older than this many seconds."""
        problem = self.scope.problem() if self.scope else "no [scope] in config"
        if self.scope is None or problem:
            raise SystemExit(problem)
        with one_pass(self.state):
            if time.time() - read_up_next(self.state)["at"] > older_than:
                self.claims.up_next = self.claims.waiting(set(tracked(self.state)), self.scope)
                self.reports.save_up_next(time.time())

    def follow_halt(self, wait: bool = True) -> list[Action] | None:
        """Stop and start agents to match the halt flag, without waiting for the next pass. None without wait while
        another process is doing so."""
        with halting(self.control, wait) as mine:
            if not mine:
                return None
            actions = self._allowed(self._halted() + self._lifted())
            self.apply(actions)
            self.tend_recurring()
            return actions

    def tend(self, key: str, now: float | None = None) -> list[Action] | None:
        """One ticket's part of a pass. None while a pass or a command holds the lock."""
        now = time.time() if now is None else now
        with one_pass(self.state, wait=False) as mine:
            if not mine:
                return None
            self.errors, self.problems = [], []
            self.post_reviews(key)
            record = self.running().get(key)
            if record is None:
                return []
            with halting(self.control, wait=False) as alone:
                if not alone:
                    return None
                halts = [a for a in self._allowed(self._halted() + self._lifted()) if a.key == key]
                self.apply(halts, now)
            actions = [] if halts else self._allowed(self._plan_one(key, record, now))
            self.apply(actions, now)
            return halts + actions + self.poll(only={key})

    def look_at_heads(self) -> list[Action] | None:
        """Look at the tickets of each repo whose main branch moved. None while the lock is held."""
        with one_pass(self.state, wait=False) as mine:
            if not mine:
                return None
            self.errors, self.problems = [], []
            return self.poll(only=set())

    def budgets(self) -> list[tuple[str, Budget]]:
        """What each tool said last, and the waits it asked for before the settings were read again."""
        return [*self.tracker.budgets(), *self.carried]

    def limited(self, now: float) -> list[str]:
        """What to tell a person while a tool makes the factory slow down."""
        found = {}
        for name, budget in self.budgets():
            if budget.wait_until > now:
                found[name] = f"{name} asked the factory to slow down, so it is waiting"
            elif budget.low(now):
                found[name] = f"{name} is near its request limit, so the factory looks less often"
        return list(found.values())

    def note_limits(self, now: float) -> None:
        self.problems += [Problem(key="", text=text, service="", since=now - 1) for text in self.limited(now)]

    def notice_trouble(self) -> None:
        try:
            trouble.notice(self.state)
            kit_changes.record(self.state)
            kit_changes.suggest(self.state)
        except Exception as e:
            self.error("looking for trouble", e)

    def find_finished(self) -> None:
        try:
            self.elsewhere.look(time.time())
        except Exception as e:
            self.error("looking for tickets finished on another computer", e)

    def settle_suggestions(self) -> None:
        try:
            suggestions.settle(self.control, self.tracker, time.time())
        except Exception as e:
            self.error("checking the tickets of suggested fixes", e)

    def tend_recurring(self) -> None:
        halt = self.halt()
        launcher = HeldLauncher(self.launcher) if self.held else self.launcher
        try:
            self.recurring.tend(lambda repos: halt.all or bool(set(repos) & set(halt.repos)), launcher)
        except Exception as e:
            self.error("tending recurring tasks", e)
        try:
            lessons.tend(self.state, self.lesson_hours, lambda of: halt.all or bool({*of} & {*halt.repos}), launcher)
        except Exception as e:
            self.error("tending the lesson run", e)
        try:
            investigate.tend(self.state, lambda of: halt.all, launcher)
        except Exception as e:
            self.error("tending the looks into rough tickets", e)
        try:
            ops.tend(self.state, halt.all, launcher)
        except Exception as e:
            self.error("tending the check of operations", e)
        try:
            teaching.tend(self.state, halt.all, launcher)
        except Exception as e:
            self.error("tending the lessons asked for", e)
        try:
            lesson_code.watch(self.state, self.tickets_dir.resolve().parent, halt.all)
        except Exception as e:
            self.error("checking the lessons against the code", e)
        try:
            repos = self.scope.repos if self.scope else ()
            plans.tend(self.control, self.state, lambda of: halt.all or bool({*of} & {*halt.repos}), launcher, repos)
        except Exception as e:
            self.error("tending plans", e)

    def reconcile(self) -> list[Action]:
        """One applied pass, unless another pass is still running."""
        with one_pass(self.state, wait=False) as mine:
            if not mine:
                return [Action("skip", "-", BUSY)]
            self.errors, self.problems = [], []
            if self.held:
                self.problems.append(Problem(key="", text=self.held, service="", since=time.time()))
            self.post_reviews()
            actions = self.plan()
            self.apply(actions)
            self.reports.save_up_next(time.time())
            self.reports.save_limits(self.limits, time.time())
            actions += self.poll()
            self.tell_models()
            self.find_finished()
            self.note_limits(time.time())
            self.reports.save_health(time.time())
        self.recurring.promote_drafts(self.error)
        self.recurring.sweep(self.error)
        self.notice_trouble()
        self.settle_suggestions()
        self.tend_recurring()
        if self.finish_merged:
            self.tidy()
        return actions


def load(path: str) -> Supervisor:
    cfg = load_config(path)
    sup = cfg["supervisor"]
    if sup["claim"] not in ("pick", "auto"):
        raise SystemExit("[supervisor] claim must be pick or auto")
    scope = Scope.from_config(cfg["scope"]) if "scope" in cfg else None
    tickets_dir = cfg.get("agent", {}).get("tickets_dir", DEFAULT_AGENT["tickets_dir"])
    clones = Path(tickets_dir).parent / "repos"
    try:
        into, every = targets(cfg), target_lists(cfg)
    except TypeError as e:
        raise SystemExit(str(e)) from e

    def goes_into(repo: str, name: str) -> str:
        key = ticket_of(name) or name.removeprefix("ai/")
        named = read_record(sup["state_dir"], key).get("branches", [])
        return target_of(every, named, repo, key, name)

    keep_label_set(sup["state_dir"], label_set(cfg).name, REAL)
    return Supervisor(
        tracker=make_tracker(
            cfg,
            scope.user if scope else "",
            lambda key: read_record(sup["state_dir"], key).get("repos", []),
            lambda b: mirror.conflict(
                mirror_path(sup["state_dir"], b.repo), clones / b.repo, b.name, goes_into(b.repo, b.name)
            ),
        ),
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
        finish_merged=sup["finish_merged"],
        lesson_hours=sup["lesson_hours"],
        targets=into,
        tickets_dir=tickets_dir,
    )


def _controls(config: str) -> list[str]:
    """Where the halt flag goes. A file that can't be read doesn't say, so it goes wherever one usually is."""
    try:
        return [load_config(config)["supervisor"]["control_dir"]]
    except (OSError, ValueError, AttributeError, TypeError) as e:
        usual = [str(DEFAULTS["state_dir"]), str(Path(SYSTEMD_CONTROL).expanduser())]
        print(f"{config} can't be read: {e}")
        print(f"The halt flag goes in {usual[0]} and {usual[1]}. A folder set elsewhere in that file is not halted.")
        return usual


def _set_halt(control: str | Path, on: bool, repo: str | None, ticket: str | None) -> None:
    """It needs only the folder of the halt flag, so that halting works with any settings."""
    halt = read_halt(control)
    if repo:
        halt.repos = sorted(set(halt.repos) | {repo} if on else set(halt.repos) - {repo})
    elif ticket:
        halt.tickets = sorted(set(halt.tickets) | {ticket} if on else set(halt.tickets) - {ticket})
    else:
        halt.all = on
    write_halt(control, halt)
    print(f"halt: {json.dumps(asdict(halt))}")


def _add_conversation_commands(sub: argparse._SubParsersAction) -> None:
    own = sub.add_parser("adopt", help="track a conversation a person started")
    own.add_argument("key", help="the ticket, or DRAFT-<name> when there is none yet")
    own.add_argument("--repo", action="append", default=[], help="a repo it touches; repeat for more")
    own.add_argument("--branch")
    conversation = os.environ.get("CLAUDE_CODE_SESSION_ID") or os.environ.get("CODEX_THREAD_ID")
    own.add_argument("--session", default=conversation, help="the conversation's ID")
    own.add_argument("--requested", action="store_true", help="the person asked for this ticket in this conversation")
    own.add_argument("--from", dest="draft", metavar="DRAFT", help="the draft this ticket was made from")
    over = sub.add_parser("handoff", help="make the factory the driver of a tracked conversation's ticket")
    over.add_argument("key")
    over.add_argument("--confirmed", action="store_true", help="the person said yes in the chat")
    back = sub.add_parser("takeback", help="make the person the driver again")
    back.add_argument("key")
    back.add_argument("--wait", action="store_true", help="return only when the factory's current run has ended")
    for name, what in (
        ("news", "print and clear the news on a ticket a person drives"),
        ("untrack", "stop tracking a person's conversation, and release its ticket"),
    ):
        sub.add_parser(name, help=what).add_argument("key")


def _conversation(sv: Supervisor, args: argparse.Namespace) -> None:
    if args.cmd == "adopt":
        try:
            listed = branch_only(load_config(args.config))
        except TypeError as e:
            raise SystemExit(str(e)) from e
        sv.conversations.adopt(args.key, args.repo, args.session, args.branch, args.requested, args.draft)
        print(f"tracking {args.key}; the person is driving")
        note = branch_only_note(args.key, listed, read_record(sv.state, args.key).get("repos", []))
        if note:
            print(note)
        if not args.session:
            print("no conversation ID: after a handover the factory rebuilds from STATE.md and handoff.json")
    elif args.cmd == "handoff":
        sv.conversations.handoff(args.key, args.confirmed)
        print(f"the factory is driving {args.key}; stop working on it here")
    elif args.cmd == "takeback":
        take_back(sv.state, args.key)
        run = awake(sv.state, args.key, args.wait)
        print(f"the person is driving {args.key}" + (f"; the factory's {run['role']} run is not over" if run else ""))
    elif args.cmd == "news":
        for event in sv.conversations.news(args.key):
            print(json.dumps(event))
    else:
        sv.conversations.untrack(args.key)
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
    sub.add_parser("cleanup", help="delete what a closed ticket left, as far as that is safe").add_argument("key")
    sub.add_parser("release", help="give a claimed ticket up, and say so on it").add_argument("key")
    sub.add_parser("claim", help="claim a ready ticket and start its agent").add_argument("key")
    again = sub.add_parser("ready", help="list the ready tickets again for the board, if its list is over a minute old")
    again.add_argument("--now", action="store_true", help="however old the list is")
    beat = sub.add_parser("heartbeat", help="record that a ticket's agent is alive")
    beat.add_argument("key")
    say = sub.add_parser("prompt", help="put a message in a ticket's inbox; its agent wakes on it")
    say.add_argument("key")
    say.add_argument("text")
    sub.add_parser("overnight", help="claim ready tickets without a person until a time").add_argument(
        "until", help="such as 08:00, or off"
    )
    sub.add_parser("features", help="which experiments the board leaves out").add_argument(
        "off", help="their files, such as tab_todos,extra_since, or none"
    )
    sub.add_parser("repos-in", help="list the repos of a group, or of a repo with submodules").add_argument("where")
    sub.add_parser("repos-add", help="put repos in factory.toml").add_argument(
        "repos", help='JSON: {"repos": [{"name", "path", "use": "use, branch or skip"}]}'
    )
    sub.add_parser("settings", help="change settings in factory.toml").add_argument(
        "changes", help='JSON: {"supervisor.max_tickets": 7}'
    )
    sub.add_parser("settings-idle", help="the settings that do nothing beside these").add_argument(
        "changes", help='JSON such as {"agent.choose.by_limits": false}, or {} for the settings as they are'
    )
    sub.add_parser("settings-check", help="whether settings can work, such as repos that exist").add_argument(
        "changes", help='JSON: {"supervisor.max_tickets": 7}, or {} for all as they are'
    )
    sub.add_parser("todo", help="open an MR that takes a to-do out of its file").add_argument(
        "request",
        help='JSON: {"repo": "portal", "file": "A-1_page_TODO.md", "heading": "...", "how": "done or delete"}',
    )
    sub.add_parser("setup-chat", help="fill in Settings in a conversation with an agent").add_argument(
        "request", help='JSON such as {"act": "say", "text": "team/portal"}'
    )
    sub.add_parser("models", help="ask the tools which models can be used, and at which efforts")
    sub.add_parser("environments", help="look at the environments now")
    sub.add_parser("environments-set", help="change the environments in factory.toml").add_argument(
        "changes", help='JSON: {"do": "add", "name": "Test"}'
    )
    sub.add_parser("environments-check", help="run a check with values that aren't saved").add_argument(
        "changes", help='JSON: {"do": "check", "env": 0, "was": "Test", "kind": "web", "values": {"url": "..."}}'
    )
    sub.add_parser("suggest", help="hide a suggested fix, or show it again").add_argument(
        "request", help='JSON: {"do": "hide", "things": ["Test|Alarms|errors"]}'
    )
    sub.add_parser("seen", help="mark things on the board's pages read, or unread").add_argument(
        "request", help='JSON: {"page": "todos", "rows": ["..."], "read": true}'
    )
    sub.add_parser("investigate", help="have an agent find out why a ticket went badly").add_argument("key")
    sub.add_parser("ops", help="talk with the agent that checks operations").add_argument(
        "request", help='JSON: {"do": "start", "text": "what to look for, or nothing"}'
    )
    sub.add_parser("teach", help="ask how something in a repo works, or delete a lesson").add_argument(
        "request", help='JSON: {"do": "ask", "question": "How does sign-in work in portal?"}'
    )
    sub.add_parser("lineup", help="claim a ready ticket as soon as there is room").add_argument("key")
    sub.add_parser("leaveline", help="take a ticket out of the line").add_argument("key")
    sub.add_parser("new", help="make a ticket that is ready for the factory").add_argument(
        "request", help='JSON: {"title": "...", "text": "...", "repo": "portal", "claim": false}'
    )
    sub.add_parser(
        "setup-look", help="what a setup ticket or a learning ticket can be about, and its text"
    ).add_argument("request", help='JSON: {"repo": "portal", "branches": ["main"]}')
    sub.add_parser("plan", help="change a plan, or make its tickets").add_argument(
        "request", help='JSON, such as {"do": "new", "name": "..."}'
    )
    sub.add_parser("recur", help="act on recurring tasks").add_argument(
        "request", help='JSON, such as {"do": "add", "ask": "...", "repos": "portal"}'
    )
    _add_conversation_commands(sub)
    sub.add_parser("watch", help="keep passing, and act on news in seconds")
    sub.add_parser("status", help="print the halt flag and running sessions")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        return _run(args)
    except ServiceError as e:
        raise SystemExit(e.short) from e
    except tomllib.TOMLDecodeError as e:
        raise SystemExit(f"{args.config} can't be read: {e}") from e


def _run(args: argparse.Namespace) -> int:
    if args.cmd == "watch":
        from factory import loop

        loop.run(args.config)
        return 0
    if args.cmd in ("repos-in", "repos-add"):
        from factory import repo_import

        if args.cmd == "repos-add":
            print(repo_import.command(args.config, args.repos))
        else:
            print(json.dumps(repo_import.found(load_config(args.config), args.where)))
        return 0
    if args.cmd == "setup-look":
        from factory import learning, onboard

        asked, cfg = json.loads(args.request), load_config(args.config)
        root = Path(cfg.get("agent", {}).get("tickets_dir", DEFAULT_AGENT["tickets_dir"])).resolve().parent
        if asked.get("learn"):
            print(json.dumps(learning.choices(cfg, root, asked["repo"], asked.get("repos"))))
        else:
            found = onboard.choices(cfg, root, asked["repo"], asked.get("branches"))
            print(json.dumps({**found, "learning": learning.with_setup()}))
        return 0
    if args.cmd == "models":
        print(catalog.command(args.config))
        return 0
    if args.cmd in ("settings", "settings-check", "settings-idle"):
        from factory import knob_checks, knobs

        if args.cmd == "settings":
            print(knobs.command(args.config, args.changes, knob_checks.refusal))
        elif args.cmd == "settings-idle":
            print(json.dumps(knobs.idle(load_config(args.config), knob_checks.asked(args.changes))))
        else:
            print(knob_checks.command(args.config, args.changes))
        return 0
    if args.cmd == "todo":
        from factory import todo_close

        print(todo_close.command(args.config, args.request))
        return 0
    if args.cmd == "setup-chat":
        from factory import setup_chat

        print(setup_chat.command(args.config, args.request))
        return 0
    if args.cmd in ("environments-set", "environments-check"):
        from factory import environment_edit

        act = environment_edit.command if args.cmd == "environments-set" else environment_edit.check
        print(act(args.config, args.changes))
        return 0
    if args.cmd in STARTS and (unmet := ready.unmet(load_config(args.config))):
        raise SystemExit(f"Nothing starts yet. {unmet[0]['text']}. Open Settings on the board.")
    if args.cmd == "halt":
        for control in _controls(args.config):
            _set_halt(control, True, args.repo, args.ticket)
    try:
        sv = load(args.config)
    except (Exception, SystemExit) as unusable:
        if args.cmd != "halt":
            raise
        print(f"No agent was interrupted, because the settings can't be used: {unusable}")
        return 0
    if args.cmd == "resume" or (args.cmd == "reconcile" and args.apply):
        sv.held = "; ".join(one["text"] for one in ready.unmet(load_config(args.config))[:1])
    actions: list[Action] = []
    if args.cmd == "heartbeat":
        sv.heartbeat(args.key)
    elif args.cmd in ("adopt", "handoff", "takeback", "news", "untrack"):
        _conversation(sv, args)
    elif args.cmd == "cleanup":
        done = sv.cleanup(args.key)
        left = f", kept {len(done.kept)}" if done.kept else ""
        print(f"Cleaned up {args.key}: deleted {len(done.deleted)}{left}")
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
    elif args.cmd == "recur":
        if sv.scope is None or sv.scope.problem():
            raise SystemExit(sv.scope.problem() if sv.scope else "no [scope] in config")
        print(sv.recurring.command(json.loads(args.request)))
        sv.tend_recurring()
    elif args.cmd == "plan":
        if sv.scope is None or sv.scope.problem():
            raise SystemExit(sv.scope.problem() if sv.scope else "no [scope] in config")
        request = json.loads(args.request)
        print(plans.command(request, sv.control, sv.state, sv.scope, sv.tracker, sv.launcher))
        if request.get("do") == "explore":
            sv.tend_recurring()
    elif args.cmd == "overnight":
        print(overnight.command(sv.control, args.until, time.time()))
    elif args.cmd == "features":
        print(features.command(sv.control, args.off))
    elif args.cmd == "environments":
        print(environments.command(args.config))
    elif args.cmd in ("lineup", "leaveline"):
        with one_pass(sv.state):
            print((line_up.add if args.cmd == "lineup" else line_up.drop)(sv.control, args.key))
    elif args.cmd == "new":
        if sv.scope is None or sv.scope.problem():
            raise SystemExit(sv.scope.problem() if sv.scope else "no [scope] in config")
        asked = json.loads(args.request)
        if asked.get("branches"):
            from factory import onboard

            onboard.keep_branches(args.config, str(asked.get("repo")), asked["branches"])
        made = partial(suggestions.made, sv.control, sv.tracker, asked.get("suggested"))
        said = suggestions.before_ticket(args.config, asked, sv.tracker, sv.scope)
        print(said or new_ticket.make(asked, sv.tracker, sv.scope, sv.claim, made))
    elif args.cmd == "investigate":
        print(investigate.ask(sv.state, args.key))
        sv.tend_recurring()
    elif args.cmd == "ops":
        print(ops.command(sv.state, json.loads(args.request)))
        sv.tend_recurring()
    elif args.cmd == "teach":
        print(teaching.command(sv.state, json.loads(args.request)))
        sv.tend_recurring()
    elif args.cmd == "suggest":
        print(suggestions.command(args.config, json.loads(args.request)))
    elif args.cmd == "seen":
        print(unread.command(sv.control, json.loads(args.request)))
    elif args.cmd == "prompt":
        sv.prompt(args.key, args.text)
    elif args.cmd == "status":
        print(
            json.dumps(
                {
                    "halt": asdict(sv.halt()),
                    "running": sv.running(),
                    "typical_ci_minutes": ci.typical_minutes(sv.state),
                },
                indent=2,
            )
        )
    elif args.cmd in ("halt", "resume"):
        if args.cmd == "resume":
            _set_halt(sv.control, False, args.repo, args.ticket)
        actions = sv.follow_halt() or []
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
