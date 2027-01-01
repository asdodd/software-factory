"""Where all tracked work stands, as a terminal table or one HTML file.

    python3 -B -m factory.board                 # refreshes in the terminal, and takes commands
    python3 -B -m factory.board --serve         # the same as a page in this machine's browser
    python3 -B -m factory.board --html          # keeps state/supervisor/board.html up to date, to look at only

Showing the board only reads local files, and calls no model. The served page also
checks the setup (factory/check.py), which asks the ticket and code tools whether they answer. On
the page, a clicked ticket opens to show more and be acted on. What a person
types goes to factory.supervisor (factory/board_input.py). A file it
can't read shows as unknown and never hides the other cards.

Each agent's latest message (factory/latest.py) shows only on a person's
screen: a terminal or the served page, not --html or piped output.
"""

import argparse
import atexit
import errno
import json
import os
import re
import shutil
import sys
import textwrap
import threading
import time
import webbrowser
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, field, replace
from functools import partial
from html import escape
from pathlib import Path
from typing import Any, NamedTuple

from factory import (
    board_tabs,
    catalog,
    check,
    choosing,
    features,
    inbox,
    key_holder,
    limits,
    naps,
    needed,
    plans,
    recurring,
    services,
    stalled,
    unread,
    went_back,
)
from factory import setup as factory_setup
from factory.agent import CI_PENDING, DEFAULT_AGENT, NOBODY, URGENT, parse_state
from factory.attention import ON_REVIEWERS, UNREVIEWED, attention
from factory.board_input import HELP, LineEditor, execute, keys, make_server, run
from factory.board_page import live_page
from factory.board_tab import Source, Things
from factory.board_views import (
    DOCUMENTS,
    Context,
    age,
    bars,
    context_html,
    finished_html,
    left_of,
    link,
    meter,
    models_html,
    ready_html,
    recurring_html,
    reported,
)
from factory.config import load_config
from factory.driver import awake, is_draft, person_drives
from factory.latest import Message, conversation, doing, latest, logs_dir, touched
from factory.local_server import LocalServer
from factory.practice import Practice
from factory.remote import SILENT, Issue
from factory.review_posts import not_posted
from factory.states import (
    ANSWER,
    ASLEEP,
    BROKE,
    BUILDING,
    CI_CHECK,
    CI_QUEUE,
    CI_RUNNING,
    CLEAN_UP,
    CLOSED,
    COLUMNS,
    HALTED,
    IDLE,
    IN_PROGRESS,
    MERGE,
    MERGED,
    NEEDS,
    NEXT,
    NOT_MADE,
    NOT_REVIEWED,
    PAUSED,
    PEOPLE,
    RETRY,
    REVIEW,
    REVIEWING,
    STUCK,
    UNLISTED,
    WAITS,
    WORKING,
    WRAP_UP,
    YOURS,
    of_column,
    style,
)
from factory.states import (
    STATES as TICKET_STATES,
)
from factory.store import (
    Finished,
    Halt,
    Model,
    ModelLimit,
    UpNext,
    computer,
    finished,
    last_events,
    left_to_do,
    page_path,
    read_cleanup,
    read_halt,
    read_health,
    read_record,
    read_up_next,
    read_watch,
    record_path,
    to_clean_up,
    tracked,
    write_atomic,
)
from factory.terminal import Terminals
from factory.tracker import KEY, UNRANKED, Scope, mr_repo
from factory.turns import line, taken
from factory.version import version

THINGS_SECONDS = 5
BROKEN = ("heartbeat", "failures")
KEYS = {column: of_column(column) for column in COLUMNS}
LABELS = {kind: label for kinds in KEYS.values() for kind, label in kinds.items()}
KINDS = {
    "unposted": STUCK,
    "uncovered": STUCK,
    "ready": MERGE,
    "merged": WRAP_UP,
    "ci-stuck": STUCK,
    "ci-canceled": STUCK,
}
UNKNOWN = "unknown"
PORT = 8421
MADE_UP = check.issue(
    "This problem is made up, to show how one looks",
    "A real one says here what to do. On the practice board there is nothing to fix.",
)
SAID_CHARS = 200
STATES = {"ok": "connected", "bad": "not connected", "wait": "checking"}
CHECK_SECONDS = 300
RECHECK_SECONDS = 30
VERIFY_SECONDS = 5
CONFIRM_SECONDS = 10
MISSED_PASSES = 3
DOCUMENT_CHARS = 200_000
TODO_ITEMS = 12
TODO_CHARS = 300
STAGES = (
    "pull",
    "ready",
    "triage",
    "plan",
    "design",
    "approve",
    "build",
    "test",
    "publish",
    "review",
    "respond",
    "deploy",
    "monitor",
    "maintain",
    "cleanup",
    "retro",
)
CORE = ("plan", "design", "build", "test", "publish", "review", "respond")
LOGGED = re.compile(r"- \d{4}-\d{2}-\d{2} ([a-z]+(?:, [a-z]+)*)\b[^:]*:\s*(.*)")
APPROVABLE = re.compile(r"approv|go-ahead", re.IGNORECASE)
STYLE = (
    """
:root { color-scheme: light dark; --bg: #f4f5f7; --card: #fff; --ink: #1c2330; --dim: #5a6475; --line: #d5dae2;
  --needs: #b45309; --failed: #b42318; }
@media (prefers-color-scheme: dark) { :root { --bg: #14181f; --card: #1e242e; --ink: #e8ebf0; --dim: #a0a9b8;
  --line: #343c49; --needs: #f0a848; --failed: #f58a80; } }
body { margin: 0; padding: 20px; background: var(--bg); color: var(--ink); font: 14px/1.45 system-ui, sans-serif; }
header { display: flex; flex-wrap: wrap; gap: 4px 16px; align-items: baseline; margin-bottom: 16px; }
h1 { font-size: 18px; margin: 0; }
header p, dt, .none { color: var(--dim); }
.problem { color: var(--failed); font-weight: 600; }
.waits { color: var(--dim); }
.stalled { color: var(--needs); font-weight: 600; }
article[data-stalled] { border-color: var(--needs); border-style: dashed; border-left: 4px solid var(--kind); }
p, dl, dd { margin: 0; }
main { display: grid; grid-template-columns: repeat(auto-fit, minmax(230px, 1fr)); gap: 16px; align-items: start; }
h2 { font-size: 14px; margin: 0 0 8px; padding-bottom: 6px; border-bottom: 2px solid var(--line); }
article { background: var(--card); border: 1px solid var(--line); border-radius: 6px; padding: 10px 12px;
  margin-bottom: 10px; overflow-wrap: anywhere; }
:root { --blue: rgb(29 95 191); --green: rgb(26 127 55); --purple: rgb(124 58 173); --teal: rgb(0 112 116);
  --merged: rgb(176 42 122); --olive: rgb(92 104 20); --brown: rgb(133 79 45); }
@media (prefers-color-scheme: dark) { :root { --blue: rgb(125 180 255); --green: rgb(95 206 124);
  --purple: rgb(205 165 255); --teal: rgb(85 205 205);
  --merged: rgb(247 130 190); --olive: rgb(186 197 92); --brown: rgb(214 165 125); } }
"""
    + style()
    + """
article { border-left: 4px solid var(--kind, var(--line)); }
article .tag { color: var(--kind); font-size: 13px; font-weight: 600; margin-bottom: 2px; }
.legend { display: flex; flex-wrap: wrap; gap: 2px 12px; margin-bottom: 10px; font-size: 12px; color: var(--dim); }
.plan a { font-weight: 600; }
.legend span::before { content: ""; display: inline-block; width: 9px; height: 9px; margin-right: 5px;
  border-radius: 2px; background: var(--kind); }
h3 { display: flex; justify-content: space-between; gap: 8px; font-size: 14px; margin: 0 0 4px; }
h3 span { color: var(--dim); font-weight: normal; white-space: nowrap; }
article p { margin-bottom: 6px; }
article .said { padding-left: 8px; border-left: 2px solid var(--line); }
.said span { color: var(--dim); }
dl { display: grid; grid-template-columns: auto 1fr; gap: 0 10px; font-size: 13px; }
.why { display: block; color: var(--dim); }
.repo ul { margin: 0; padding-left: 14px; list-style: none; }
.repo ul ul { color: var(--dim); }
"""
)


class Place(NamedTuple):
    column: str
    note: str
    kind: str = ""


@dataclass
class Item:
    """One MR, or a pushed branch that has none, as a line under its repo."""

    text: str
    url: str
    mr: str = ""
    progress: list[str] = field(default_factory=list)


@dataclass
class Card:
    key: str
    column: str
    driver: str = UNKNOWN
    note: str = ""
    active: float | None = None
    facts: list[tuple[str, str]] = field(default_factory=list)
    said: str = ""
    said_at: float = 0
    said_by: str = "Agent"
    doing: str = ""
    calls: tuple[str, ...] = ()
    url: str = ""
    links: dict[str, list[tuple[str, str]]] = field(default_factory=dict)
    repos: dict[str, list[Item]] = field(default_factory=dict)
    kind: str = ""
    title: str = ""
    status: str = ""
    priority: str = ""
    rank: int = UNRANKED
    problem: str = ""
    moved: float = 0
    """When something last happened to it, other than the factory looking at its CI."""
    stalled: str = ""
    """Why it may be stuck, or that it has waited for a person for long."""
    approve: bool = False
    closed_to: str = ""
    plan: tuple[str, str] | None = None
    """(id, name) of the plan it is a ticket of."""


@dataclass(frozen=True)
class Top:
    """What goes above the columns: the tickets that can be claimed, and what each model has left."""

    up_next: list[dict]
    auto: bool
    limits: list[Model]
    limits_at: float
    held: int = 0
    max_tickets: int = 0
    working: int = 0
    max_agents: int = 0
    checked_at: float = 0
    issues: list[Issue] = field(default_factory=list)
    late: bool = False
    checking: bool = False
    lights: list[tuple[str, str]] = field(default_factory=list)
    suspect: bool = False
    unlimited: list[tuple[str, str]] = field(default_factory=list)
    """(default model, its steps) for each without a limit to show."""


@dataclass(frozen=True)
class Sources:
    state: Path
    control: Path
    tickets: Path
    lease: float
    max_restarts: int
    max_failures: int
    max_tickets: int
    overdue: float = 900
    max_agents: int = 1
    subscribed: bool = False
    defaults: dict[str, str] = field(default_factory=dict)
    """Each default model, with the steps it is for."""
    stuck: float = 3600

    @classmethod
    def from_config(cls, path: str) -> "Sources":
        cfg = load_config(path)
        sup = cfg["supervisor"]
        return cls(
            Path(sup["state_dir"]),
            Path(sup["control_dir"]),
            Path(cfg.get("agent", {}).get("tickets_dir", DEFAULT_AGENT["tickets_dir"])),
            sup["lease_minutes"] * 60,
            sup["max_restarts"],
            sup["max_failures"],
            sup["max_tickets"],
            MISSED_PASSES * 60 * max(5, sup["poll_minutes"]),
            sup["max_agents"],
            limits.is_subscription(cfg.get("limits", {})),
            choosing.defaults({**DEFAULT_AGENT, **cfg.get("agent", {})}),
            sup["stuck_minutes"] * 60,
        )

    def again(self, path: str) -> "Sources":
        """The settings as they are now. What is where stays: moving that needs a restart."""
        return replace(self.from_config(path), state=self.state, control=self.control, tickets=self.tickets)


def clean(text: object) -> str:
    """One line with nothing a terminal would act on."""
    return " ".join("".join(c if c.isprintable() else " " for c in str(text)).split())


def _try(read: Callable[[], Any], default: Any) -> Any:
    try:
        return read()
    except (OSError, ValueError):
        return default


def _mr_state(mr: dict, record: dict) -> str:
    """As `open, CI passed, conflict`; CI and conflicts matter only while it is open.

    After an agent's run, what was last seen of the MR is out of date until the next look.
    """
    state = str(mr.get("state", UNKNOWN))
    if state != "open":
        return state
    if record.get("ci") == "unknown":
        return f"{state}, checking CI and conflicts"
    conflict = ", checking for conflicts" if mr.get("checking") else ", conflict" if mr.get("conflict") else ""
    ci = "in queue" if mr.get("ci") == "running" and mr.get("queued") else mr.get("ci", UNKNOWN)
    return f"{state}, {'no CI' if ci == 'none' else f'CI {ci}'}{conflict}"


def _with_ci(record: dict, watch: dict, news: str) -> Place:
    """Where an open MR stands that a person has nothing to do about yet, or a branch that has no MR."""
    if watch.get("branches") and not watch.get("mrs"):
        return Place(NEEDS, "The branch is pushed and has no MR yet", WRAP_UP)
    if watch.get("polled") and not watch.get("mrs") and record.get("ci") is None:
        return Place(NEEDS, "Its agent waits for a review, but no MR or branch of it was found", WRAP_UP)
    runs = [mr for mr in watch.get("mrs", {}).values() if mr.get("state") == "open" and mr.get("ci") == "running"]
    held = f"; {news} held until it ends" if news else ""
    if record.get("ci") == "running" and not (runs and all(mr.get("queued") for mr in runs)):
        return Place(REVIEW, f"CI is running on the MR{held}", CI_RUNNING)
    if record.get("ci") == "unknown":
        return Place(REVIEW, f"The agent just finished; its MR's CI and conflicts are looked at next{held}", CI_CHECK)
    if record.get("ci") in (None, "running"):
        return Place(REVIEW, f"The MR is open, and its CI has not started{held}", CI_QUEUE)
    return Place(IDLE, f"The agent goes on shortly{f': {news}' if news else ''}", NEXT)


def _next_step(events: list[dict]) -> str:
    """What the agent will do when it gets its turn, in a few words."""
    kinds = {e["kind"] for e in events}
    if "review" in kinds:
        return "review the MR"
    told = {
        "start": "start the ticket",
        "conflict": "resolve a conflict",
        "pipeline": "fix the failed CI",
        "findings": "handle the review's findings",
        "review_changes": "put right what the review changed",
        "continue": "go on where it stopped",
        "fields": "fix the fields of STATE.md",
        "cleanup": "list what to clean up",
        "ticket": "read the edited ticket",
        "merged": "check the MRs that are left",
    }
    said = sum(e["kind"] not in told for e in events)
    steps = [text for kind, text in told.items() if kind in kinds]
    return ", ".join(steps + ([f"answer {said} message{'s' if said != 1 else ''}"] if said else []))


def _in_line(state: Path, key: str, events: list[dict], now: float) -> Place:
    """A ticket that is ready to go on, and waits until an agent is free."""
    ahead = [other for other, _ in line(state, now)]
    busy = [other for other in tracked(state) if awake(state, other)]
    place = f"number {ahead.index(key) + 1} in line" if key in ahead else "in line"
    why = f"; {', '.join(busy)} {'is' if len(busy) == 1 else 'are'} running" if busy else ""
    return Place(IDLE, f"Waiting for a free agent to {_next_step(events)}: {place}{why}", NEXT)


def _unread(events: list[dict], run: dict | None) -> list[dict]:
    """The person's messages no agent has yet. They stay in the inbox until the run that got them ends."""
    since = run["since"] if run and run["role"] == "work" else 0
    return [event for event in events if event["from_person"] and event["received"] > since]


def _place(src: Sources, key: str, record: dict, fields: dict[str, str], halt: Halt, watch: dict, now: float) -> Place:
    """The card's column, one sentence on why, and which of the column's kinds it is."""
    mine = person_drives(record)
    waiting = fields.get("waiting on", "") if mine else record.get("waiting", "")
    pending = [event for _, event in inbox.pending(src.state, key)]
    events = len(pending)
    news = f"{events} new event{'s' if events != 1 else ''}" if events else ""
    beat = now - record.get("heartbeat", 0) <= src.lease
    if record.get("stopped"):
        return Place(IDLE, record["stopped"], HALTED)
    halted = halt.why(key, record.get("repos", []))
    if halted:
        return Place(IDLE, halted + (f"; {news} held" if news else ""), HALTED)
    if record.get("halted"):
        return Place(IDLE, "resuming", NEXT)
    run = awake(src.state, key)
    if run:
        spent = age(now - run["since"])
        note = f"{run['role']} agent, " + ("just started" if spent == "now" else f"started {spent} ago")
        held = len(_unread(pending, run))
        if held:
            note += f". It gets your {'message' if held == 1 else f'{held} messages'} when this run ends"
        return Place(WORKING, note, REVIEWING if run["role"] == "review" else BUILDING)
    if mine:
        if beat:
            return Place(NEEDS, "in your conversation" + (f"; {news}" if news else ""), YOURS)
        if news:
            return Place(NEEDS, f"{news} for your conversation", WRAP_UP)
        if record.get("ci") == "failed" or record.get("conflict"):
            conflict = "There is a conflict with the target branch"
            return Place(NEEDS, "CI failed" if record.get("ci") == "failed" else conflict, STUCK)
        if waiting.lower() in ON_REVIEWERS:
            if record.get("ci") == "running":
                return _with_ci(record, watch, news)
            return Place(IDLE, f"Waiting on: {waiting}", PEOPLE)
        if waiting.lower() not in NOBODY:
            return Place(NEEDS, f"Waiting on: {waiting}", ANSWER)
        return Place(NEEDS, "in your conversation", YOURS)
    if "queued" in record and pending and beat:
        return _in_line(src.state, key, pending, now)
    stale = not beat and record.get("restarts", 0) >= src.max_restarts
    need = attention(src.state, key, record, stale, src.max_failures)
    if not stale and any(e["from_person"] and e["received"] > record.get("last_wake", 0) for e in pending):
        return Place(IDLE, "your reply is queued for the agent", NEXT)
    if need:
        note = need[1].replace("eply here", "eply on the ticket")
        return Place(IDLE, note, BROKE) if need[0] in BROKEN else Place(NEEDS, note, KINDS.get(need[0], ANSWER))
    if waiting.lower() in ON_REVIEWERS:
        if record.get("unread") and record.get("mrs") in ("merged", "closed"):
            return Place(IDLE, "The ticket couldn't be read. The factory will try again first", RETRY)
        if any(e["kind"] in URGENT for e in pending):
            return Place(IDLE, f"The agent goes on shortly: {news}", NEXT)
        behind = next(
            (mr["behind"] for mr in watch.get("mrs", {}).values() if mr.get("state") == "open" and mr.get("behind")), ""
        )
        if behind and record.get("ci") in ("passed", "none"):
            return Place(
                IDLE,
                f"Has a conflict. Its agent fixes it once {behind} is merged. Message it to fix it now",
                NEXT,
            )
        return _with_ci(record, watch, news)
    if record.get("retry_at", 0) > now and record.get("last_error"):
        return Place(IDLE, f"{record['last_error']}; tries again in {age(record['retry_at'] - now)}", RETRY)
    if not news:
        return Place(IDLE, "asleep", ASLEEP)
    if record.get("ci") in CI_PENDING and not any(e["kind"] in URGENT for e in pending):
        kind = CI_RUNNING if record["ci"] == "running" else CI_CHECK
        return Place(REVIEW, f"Once CI ends, its agent goes on: {_next_step(pending)}", kind)
    return Place(IDLE, f"Next: {_next_step(pending)}", NEXT)


def _calls(key: str, record: dict, halt: Halt) -> tuple[str, ...]:
    """The commands that would do something to this ticket now."""
    if is_draft(key):
        return ("context",)
    if record.get("stopped"):
        return ()
    mine, halted = person_drives(record), halt.why(key, record.get("repos", []))
    found = ["context"] + ([] if mine and halted else ["handoff" if mine else "takeback"]) + ["release"]
    if key in halt.tickets:
        found.append("resume")
    elif not halted:
        found.append("halt")
    return tuple(found)


def _repos(record: dict, watch: dict) -> dict[str, list[Item]]:
    """Each repo of the ticket with its MRs, open ones first, and its branches that have none."""
    found: dict[str, list[Item]] = {}
    for name, mr in sorted(watch.get("mrs", {}).items(), key=lambda item: item[1].get("state") != "open"):
        repo = mr_repo(name)
        text = f"{name.removeprefix(repo + ' ')} ({_mr_state(mr, record)})"
        found.setdefault(clean(repo), []).append(Item(clean(text), mr.get("url", ""), name))
    unopened = watch.get("unopened", {})
    for name, url in watch.get("branches", {}).items():
        repo, _, branch = name.rpartition(" ")
        conflict = ", conflict" if unopened.get(name, {}).get("conflict") else ""
        found.setdefault(clean(repo), []).append(Item(clean(f"{branch} (no MR yet{conflict})"), url))
    for repo in record.get("repos", []):
        found.setdefault(clean(repo), [])
    return found


def _stages(text: str, fields: dict[str, str], role: str) -> list[str]:
    """The stages that are complete, the one the ticket is on and the next, as far as STATE.md says."""
    done: set[str] = set()
    for entry in text.partition("\n## Log")[2].splitlines():
        logged = LOGGED.match(entry)
        if logged and not logged[2].lower().startswith("fail"):
            done.update(name for name in logged[1].split(", ") if name in STAGES)
    stage, _, status = fields.get("stage", "").partition("(")
    stage, status, following = stage.strip(), status.rstrip(") "), fields.get("next", "")
    on = ""
    if stage and status == "pass":
        done.add(stage)
    elif stage:
        done.discard(stage)
        said = {"": "", "running": "", "fail": "failed"}.get(status, status)
        on = f"{stage} ({said})" if said else stage
    if role == "review" and (status == "pass" or not stage):
        on, following = "review", "respond"
    elif role == "work" and status == "pass" and following not in ("", "done"):
        on = "respond" if following == "review" else following
        following = CORE[CORE.index(on) + 1] if on in CORE[:-1] else ""
    done -= {on, following}
    if following in (on, on.partition(" (")[0]):
        following = ""
    order = sorted(done, key=lambda name: (STAGES.index(name) if name in STAGES else len(STAGES), name))
    parts = (("Done", ", ".join(order)), ("Now", on), ("Next", following))
    return [clean(f"{name}: {value}") for name, value in parts if value]


def _card(src: Sources, key: str, record: dict, halt: Halt, logged: dict[str, float], now: float) -> Card:
    text = _try(lambda: (src.tickets / key / "STATE.md").read_text(errors="replace"), "")
    fields = parse_state(text)
    watch = _try(lambda: read_watch(src.state, key), {})
    column, note, kind = _place(src, key, record, fields, halt, watch, now)
    if record.get("unreviewed") and kind != REVIEWING:
        kind = NOT_REVIEWED if kind == MERGE else kind
        note = note if UNREVIEWED in note else f"{UNREVIEWED}. {note}"
    if (said := not_posted(record)) and kind != REVIEWING and said not in note:
        note = f"{said}. {note}"
    mine = person_drives(record)
    run = awake(src.state, key)
    times = [
        max((at for event, at in logged.items() if event != "ci"), default=None),
        record.get("started"),
        record.get("last_wake"),
        run and run["since"],
        record.get("heartbeat") if mine else None,
    ]
    stages = _stages(text, fields, run["role"] if run else "")
    attempts = fields.get("attempts", "")
    facts = [("Stages", "; ".join(stages)), ("Attempts", "" if attempts.partition("/")[0] == "0" else attempts)]
    if models := choosing.told(record.get("worked", [])):
        facts.append(("Models", "; ".join(models)))
    return Card(
        key,
        column,
        "you" if mine else "factory",
        clean(note),
        max((t for t in [*times, logged.get("ci")] if t), default=None),
        [(name, clean(value)) for name, value in facts if value],
        calls=_calls(key, record, halt),
        url=watch.get("url", ""),
        kind=kind,
        links={"Stages": [(part, "") for part in stages]} | {"Models": [(one, "") for one in models]},
        repos=_repos(record, watch),
        title=clean(watch.get("title", "")),
        status=clean(watch.get("status", "")),
        priority=clean(watch.get("priority", "")),
        rank=watch.get("rank", UNRANKED),
        approve=not mine and kind == ANSWER and bool(APPROVABLE.search(record.get("waiting", ""))),
        closed_to="Say it in your conversation" if mine else "",
        moved=max((t for t in times if t), default=0),
    )


def _job_line(job: dict) -> str:
    """As `test: Run tests, step 4 of 9`, or `test: job 2 of 5` where there are no steps."""
    if not job["of"]:
        return job["job"]
    step = f"{job['step']}, step" if job["step"] else "job"
    return f"{job['job']}: {step} {job['at']} of {job['of']}"


def _add_progress(card: Card, record: dict, state: Path) -> None:
    """Job and step names are unchecked text from the repo, so like a title they go only where a person reads them."""
    if record.get("stopped") or record.get("ci") == "unknown":
        return
    mrs = _try(lambda: read_watch(state, card.key), {}).get("mrs", {})
    for item in (item for items in card.repos.values() for item in items):
        mr = mrs.get(item.mr, {})
        if mr.get("state") == "open":
            item.progress = [clean(_job_line(job)) for job in mr.get("progress", [])]


def _untracked(record: dict) -> str:
    names = ", ".join(record.get("untracked", []))
    return names and (
        f"No address for {names}. Its MR, CI and conflicts aren't shown here. "
        "Add it to [code.projects]. The agent's next run picks it up"
    )


def _to_do(points: list[str]) -> list[tuple[str, str]]:
    return [(point[:TODO_CHARS], "") for point in map(clean, points) if point][:TODO_ITEMS]


def _by_computer(entries: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """(computer, text) entries as rows: each computer's name once, above its own. The code host's come first."""
    rows = [(text, "") for where, text in entries if not where]
    for name in dict.fromkeys(where for where, _ in entries if where):
        rows.append((f"On {clean(name)}:", ""))
        rows += [(text, "") for where, text in entries if where == name]
    return rows


def _still_there(src: Sources, key: str, task: Finished) -> list[tuple[str, str]]:
    """What is left to clean up, with full paths. Nothing once Clean Up has said what it kept."""
    if "kept" in task:
        return []
    here, root = computer(), Path(os.path.abspath(src.tickets)).parent
    folders = [root / "worktrees" / key / repo for repo in task["repos"]] + [root / src.tickets.name / key]
    left = [(here, clean(folder)) for folder in folders if folder.is_dir()]
    clones = task.get("clones", {})
    left += [(other, clean(f"{there}/worktrees/{key}")) for other, there in clones.items() if other != here]
    with_mr = dict.fromkeys(mr_repo(name) for name in task["mrs"])
    return _by_computer(left + [("", clean(f"branch {task['branch']} in {repo}")) for repo in with_mr])


def _kept(task: Finished) -> list[tuple[str, str]]:
    """What Clean Up kept, each with its reason on a line of its own."""
    return _by_computer([(k["computer"], f"{clean(k['what'])}\n{clean(k['why'])}") for k in task.get("kept", [])])


def _in_a_line(rows: list[tuple[str, str]]) -> str:
    """A list's rows for the terminal."""
    return ", ".join(text.replace("\n", " - ") for text, _ in rows).replace(":, ", ": ")


def _cleanup_card(src: Sources, key: str) -> Card:
    """A closed ticket's last card. A branch that never had an MR is not listed: it may be unmerged work."""
    task = read_cleanup(src.state, key)
    points = task["todo"] if "todo" in task else left_to_do(src.tickets / key / "CLEANUP.md")
    links = {
        "MRs": [(clean(name), url) for name, url in task["mrs"].items()],
        "To do": _to_do(points),
        "Clean up": _still_there(src, key, task),
        "Kept": _kept(task),
        "Models": [(clean(one), "") for one in task.get("models", [])],
    }
    said = "Clean Up kept some of what it left behind" if task.get("kept") else "Clean up what it left behind"
    note = f"{task['reason'].capitalize()}. {said}"
    elsewhere = [name for name in task.get("clones", {}) if name != computer()]
    if elsewhere:
        note += f". It has clones on {', '.join(elsewhere)}. Clean Up can't reach those from this computer"
    return Card(
        key,
        NEEDS,
        "you",
        clean(note),
        task["at"],
        [(name, _in_a_line(there)) for name, there in links.items() if there],
        calls=("cleanup", "cleaned") if points or task.get("kept") else ("cleanup",),
        url=task["url"],
        links=links,
        kind=CLEAN_UP,
        title=clean(task["title"]),
        priority=clean(task["priority"]),
        rank=task["rank"],
        closed_to="Its agent has finished",
    )


def _short(text: str) -> str:
    text = clean(text)
    return text if len(text) <= SAID_CHARS else text[: SAID_CHARS - 1].rstrip() + "…"


def _doing(src: Sources, key: str, record: dict, logs: Path) -> tuple[str, Message] | None:
    """(who, what) of the run in progress, from its agent's last tool call."""
    run, sessions = awake(src.state, key), record.get("sessions")
    if not run or not isinstance(sessions, dict):
        return None
    act = doing(logs, sessions.get(run["role"]))
    return (_speaker(run["role"]), act) if act and act.at >= run["since"] else None


def _speaker(role: str) -> str:
    return "Reviewer" if role == "review" else "Agent"


def _add_message(src: Sources, card: Card, record: dict, logs: Path) -> None:
    sessions = record.get("sessions")
    roles = {"chat": record.get("chat"), **(sessions if isinstance(sessions, dict) else {})}
    said = [(message, role) for role, session in roles.items() if (message := latest(logs, [session]))]
    if said:
        message, role = max(said)
        card.said, card.said_at, card.said_by = _short(message.text), message.at, _speaker(role)
    now = _doing(src, card.key, record, logs)
    if now:
        card.doing = f"{now[0]}, doing now: {_short(now[1].text)}"


def _stalled(src: Sources, card: Card, record: dict, logs: Path | None, now: float) -> str:
    run, since, seen, moves = awake(src.state, card.key), card.moved or now, False, False
    if run:
        grew = touched(logs, record.get("sessions", {}).get(run["role"])) if logs else 0
        since, seen = max(run["since"], grew), grew >= run["since"]
    elif card.kind == NEXT:
        waits = bool(record.get("halted") or inbox.pending(src.state, card.key))
        moves = waits and not any(awake(src.state, other) for other in tracked(src.state))
    quiet = now - since - naps.slept(src.state, since, now)
    return stalled.why(card.kind, quiet, src.stuck, seen, moves)


def _waiting_card(plan: plans.Plan, box: plans.Box, found: dict) -> Card:
    """A ticket of a started plan that nobody has claimed yet."""
    state, waits = found["state"], found.get("waits", "")
    said = {
        PAUSED: "Its plan is paused" + (f". It waits for {waits}" if waits else ""),
        WAITS: f"Waits for {waits}",
        NEXT: "Its plan claims it when there is room",
        UNLISTED: "The last look didn't find it ready in the ticket tool",
    }
    return Card(
        box["ticket"],
        TICKET_STATES[state].column,
        "factory",
        clean(said.get(state, "")),
        url=found["url"],
        kind=state,
        title=clean(box["title"]),
        closed_to="No agent works on it yet",
        plan=(plan["id"], clean(plan["name"])),
    )


def cards(src: Sources, now: float, logs: Path | None = None) -> list[Card]:
    """Every tracked ticket's card. With logs, each also has its title, its status and its agent's latest message."""
    halt = read_halt(src.control)
    logged = last_events(src.state)
    own = _problems(src)
    found = []
    for key in sorted({*tracked(src.state), *to_clean_up(src.state)}):
        try:
            record = read_record(src.state, key)
            if not record and key in to_clean_up(src.state):
                found.append(_cleanup_card(src, key))
            elif record:
                card = _card(src, key, record, halt, logged.get(key, {}), now)
                card.problem = clean(own.get(key, "") or _untracked(record))
                if logs:
                    _add_message(src, card, record, logs)
                    _add_progress(card, record, src.state)
                card.stalled = _stalled(src, card, record, logs, now)
                found.append(card)
        except (OSError, ValueError, TypeError, AttributeError, KeyError) as e:
            found.append(
                Card(
                    key,
                    IDLE,
                    note=f"its files can't be read: {type(e).__name__}",
                    kind=BROKE,
                    rank=-1,
                    calls=("release",),
                    closed_to="Its files can't be read",
                )
            )
    found += _planned(src, found)
    if not logs:
        found = [replace(card, title="", status="", priority="") for card in found]
    return sorted(found, key=lambda c: (c.kind == CLEAN_UP, c.rank, c.kind != BROKE, not c.stalled, c.active or 0))


def _planned(src: Sources, found: list[Card]) -> list[Card]:
    """Names each card's plan, and gives the cards of the started plans' tickets that have none."""
    there, added = {card.key: card for card in found}, []
    for plan in plans.every(src.control):
        named = (plan["id"], clean(plan["name"]))
        states = plans.progress(src.state, plan) if "going" in plan else {}
        for box in plan["boxes"]:
            key = box.get("ticket")
            if not key:
                continue
            if card := there.get(key):
                card.plan = card.plan or named
            elif states and states[box["id"]]["state"] not in (NOT_MADE, IN_PROGRESS, MERGED, CLOSED):
                there[key] = _waiting_card(plan, box, states[box["id"]])
                added.append(there[key])
    return added


def _held(state: Path) -> int:
    """How many tickets count towards max_tickets, as the supervisor counts them."""

    def counts(key: str) -> bool:
        record = read_record(state, key)
        return bool(record) and not person_drives(record)

    return sum(_try(partial(counts, key), True) for key in tracked(state))


def _problems(src: Sources) -> dict[str, str]:
    """Each ticket's own problem, without those that everything has."""
    problems = read_health(src.state)["problems"]
    everywhere = {p["text"] for p in problems if not p["key"]}
    return {p["key"]: p["text"] for p in problems if p["text"] not in everywhere}


def _issues(src: Sources, setup: list[Issue], now: float, looked: float) -> list[Issue]:
    """What is wrong with the factory itself. One ticket's own problem is on its card, or its Up Next row.

    Whether a service answers is taken from `setup` when that is newer than the last pass."""
    health, found = read_health(src.state), list(setup)
    if now - health["at"] > src.overdue:
        found.append(
            check.issue(
                "The factory has stopped checking" if health["at"] else "The factory isn't running",
                "What you see may be old. Start it with python3 -m factory or its factory-watch service.",
            )
        )
    found += [
        check.issue(p["text"], "", *filter(None, [p["service"]]))
        for p in health["problems"]
        if not p["key"] and p["since"] < health["at"] and not (p["text"].endswith(SILENT) and looked > health["at"])
    ]
    found += check.signed_out(src.state, computer())
    return list({one["text"]: one for one in reversed(found)}.values())[::-1]


def _ready(src: Sources) -> UpNext:
    """The ready tickets the last pass found, without those claimed since."""
    waiting = read_up_next(src.state)
    return UpNext(
        at=waiting["at"],
        auto=waiting["auto"],
        tickets=[t for t in waiting["tickets"] if not record_path(src.state, t["key"]).exists()],
    )


def _limited(src: Sources, now: float) -> tuple[list[Model], float]:
    """(what limits us, when that was asked): the provider's models or the subscription, never both."""
    return limits.now(src.state, src.control, {"by": limits.SUBSCRIPTION} if src.subscribed else {}, now)


def top(src: Sources, now: float, titled: bool = False, setup: list[Issue] | None = None, looked: float = 0) -> Top:
    waiting, health, (models, asked_at) = _ready(src), read_health(src.state), _limited(src, now)
    shown = [
        {
            "key": t["key"],
            "priority": clean(t["priority"]) if titled else "",
            "title": clean(t["title"]) if titled else "",
            "waits": t["waits_for"] and f"waits for {clean(', '.join(t['waits_for']))}",
        }
        for t in waiting["tickets"]
    ]
    chosen = [m for m in models if m["chosen"] or m["model"] in src.defaults]
    chosen = chosen if chosen or src.defaults else models
    with_bars = {m["model"] for m in chosen if bars(m)}
    return Top(
        shown,
        waiting["auto"],
        chosen,
        asked_at,
        _held(src.state),
        src.max_tickets,
        _try(partial(taken, src.state), 0),
        src.max_agents,
        health["at"],
        _issues(src, setup or [], now, looked),
        now - health["at"] > src.overdue,
        suspect=any(not p["key"] for p in health["problems"]),
        unlimited=[(model, steps) for model, steps in src.defaults.items() if model not in with_bars],
    )


def _since(card: Card, now: float) -> str:
    at = card.moved if card.stalled else card.active
    return age(now - at) if at else UNKNOWN


def _said(card: Card, now: float) -> str:
    """Who said the card's message and when, as `Agent, 3m ago:` or `Reviewer, just now:`"""
    spent = age(now - card.said_at)
    return f"{card.said_by}, " + ("just now:" if spent == "now" else f"{spent} ago:")


def _name(card: Card) -> str:
    if is_draft(card.key):
        return f"{card.key} (no ticket yet)"
    return f"{card.key}: {card.title}" if card.title else card.key


def _count(above: Top) -> str:
    full = ", so finish one first" if above.held >= above.max_tickets else ""
    return f"{above.held} of {above.max_tickets} claimed{full}"


def _working(above: Top) -> str:
    return f"{above.working} of {above.max_agents} agents working"


def _up_next_head(above: Top) -> str:
    return f"Up next ({len(above.up_next)}{', claimed automatically' if above.auto else ''})"


def _up_next_names(above: Top) -> list[tuple[str, str]]:
    return [
        (t["key"], " - ".join(x for x in (t["key"], t["priority"], t["title"], t["waits"]) if x)) for t in above.up_next
    ]


def _limits_age(above: Top, now: float) -> str:
    """How old the oldest number shown is, once that is over a minute."""
    at = min((m.get("at", above.limits_at) for m, _, _ in _left(above)), default=now)
    return "" if age(now - at) == "now" else reported(at, now)


def _left(above: Top) -> list[tuple[Model, ModelLimit, int]]:
    return [(m, *found) for m in above.limits for found in bars(m)]


def _notes(above: Top) -> list[str]:
    return [m["note"] for m in above.limits if "note" in m]


def _checked(above: Top, now: float) -> str:
    if above.checking:
        return "Checking connections..."
    if not above.checked_at:
        return "Factory has not checked yet"
    spent = age(now - above.checked_at)
    return "Factory last checked just now" if spent == "now" else f"Factory last checked {spent} ago"


def _top_text(above: Top, now: float, width: int) -> list[str]:
    lines = [_checked(above, now), *(f"! {one['text']}. {one['fix']}" for one in above.issues)]
    if shown := _left(above):
        lines.append(
            "  ".join([
                *(f"{clean(m['name'])}: {clean(left_of(one, left))}" for m, one, left in shown),
                _limits_age(above, now),
            ]).rstrip()
        )
    lines += _notes(above)
    if above.max_tickets:
        lines += [_count(above), _working(above)]
    if above.up_next:
        lines += ["", _up_next_head(above).upper(), *(f"  {name}" for _, name in _up_next_names(above))]
    return [line if len(line) <= width else line[: width - 1] + "…" for line in lines]


def as_text(found: list[Card], now: float, width: int, bold: bool = False, above: Top | None = None) -> str:
    lines = [f"Software Factory  {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(now))}"]
    lines += _top_text(above, now, width) if above else []
    for column in COLUMNS:
        there = [c for c in found if c.column == column]
        head = f"{column.upper()} ({len(there)})"
        lines += ["", f"\x1b[1m{head}\x1b[0m" if bold else head]
        for c in there:
            known = [("Priority", c.priority), ("Status", c.status), *c.facts]
            facts = "  ".join(f"{name}: {value}" for name, value in known if value)
            state = f"  [{c.driver}]  {_since(c, now)}"
            name, room = f"  {_name(c)}", max(width - len(state), len(c.key) + 3)
            head = (name if len(name) <= room else name[: room - 1] + "…") + state
            lines.append(head if len(head) <= width else head[: width - 1] + "…")
            said = f"{_said(c, now)} {c.said}" if c.said else ""
            plan = c.plan[1] if c.plan else ""
            for detail in (
                c.problem and f"! {c.problem}",
                c.stalled and f"! {c.stalled}",
                c.note,
                plan and f"Plan: {plan}",
                said,
                c.doing,
                facts,
            ):
                lines += textwrap.wrap(detail, max(width, 20), initial_indent=" " * 6, subsequent_indent=" " * 6)
            for indent, part in _repo_lines(c):
                lines += textwrap.wrap(
                    part, max(width, 20), initial_indent=" " * indent, subsequent_indent=" " * indent
                )
    return "\n".join(lines)


def _repo_lines(c: Card) -> list[tuple[int, str]]:
    """(indent, text) of the terminal's MRs block."""
    lines = [(6, "MRs:")] if c.repos else []
    for repo, items in c.repos.items():
        lines.append((8, repo))
        for item in items:
            lines += [(10, item.text), *((12, job) for job in item.progress)]
    return lines


def _repo_html(repo: str, items: list[Item]) -> str:
    lines = ""
    for item in items:
        jobs = "".join(f"<li>{escape(job)}</li>" for job in item.progress)
        lines += f"<li>{link(item.text, item.url)}{f'<ul>{jobs}</ul>' if jobs else ''}</li>"
    return f'<div class="repo">{escape(repo)}{f"<ul>{lines}</ul>" if lines else ""}</div>'


def _line_html(text: str, url: str) -> str:
    text, _, why = text.partition("\n")
    return f"<div>{link(text, url)}{f'<span class=why>{escape(why)}</span>' if why else ''}</div>"


def _rows(c: Card, buttons: bool) -> str:
    rows = [("Ticket", link(c.key, c.url))] if c.url else []
    said_elsewhere = c.kind == CLEAN_UP or buttons and {"takeback", "handoff"} & set(c.calls)
    known = (("Priority", c.priority), ("Status", c.status), ("Driver", "" if said_elsewhere else c.driver))
    rows += [(name, escape(value)) for name, value in known if value]
    lists = {name: "".join(_line_html(*one) for one in there) for name, there in c.links.items()}
    rows += [(name, lists.get(name, escape(value))) for name, value in c.facts]
    if c.repos:
        rows.append(("MRs", "".join(_repo_html(*one) for one in c.repos.items())))
    return "".join(f"<dt>{escape(name)}</dt><dd>{value}</dd>" for name, value in rows)


def _columns(found: list[Card], now: float, buttons: bool = False) -> str:
    parts = []
    for column in COLUMNS:
        there = [c for c in found if c.column == column]
        name = escape(column)
        parts.append(f'<section data-column="{name}"><h2>{name} ({len(there)})</h2>')
        key = "".join(f'<span data-kind="{kind}">{escape(label)}</span>' for kind, label in KEYS[column].items())
        parts.append(f'<div class="legend">{key}</div>')
        for c in there:
            said = f'<p class="said"><span>{_said(c, now)}</span> {escape(c.said)}</p>' if c.said else ""
            busy = f'<p class="said">{escape(c.doing)}</p>' if c.doing else ""
            problem = f'<p class="problem">{escape(c.problem)}</p>' if c.problem else ""
            slow = f'<p class="stalled">{escape(c.stalled)}</p>' if c.stalled else ""
            tag = f'<p class="tag">{escape(LABELS[c.kind])}</p>' if c.kind else ""
            plan = ""
            if c.plan:
                plan = f'<p class="plan">Plan: <a href="#execute" data-plan="{c.plan[0]}">{escape(c.plan[1])}</a></p>'
            parts.append(
                f'<article data-key="{escape(c.key)}" data-kind="{c.kind}" data-closed="{escape(c.closed_to)}"'
                f' data-calls="{" ".join(c.calls)}"{" data-stalled" if c.stalled else ""}>'
                f"<h3>{escape(_name(c))}<span>{escape(_since(c, now))}</span></h3>"
                f'<div class="body">{tag}{problem}{slow}<p>{escape(c.note)}</p>'
                f'<div class="more">{plan}{said}{busy}<dl>{_rows(c, buttons)}</dl></div></div></article>'
            )
        if not there:
            parts.append('<p class="none">Nothing here</p>')
        parts.append("</section>")
    return "".join(parts)


def _to_setting(one: Issue) -> str:
    if "setting" not in one:
        return ""
    return f' <a href="#settings" data-setting="{escape(one["setting"])}">Open Setting</a>'


def _top_html(above: Top, now: float) -> str:
    lights = "".join(
        f'<a href="#issues" data-state="{state}" title="{name}: {STATES[state]}">{name}</a>'
        for name, state in above.lights
    )
    left = "".join(
        f'<label title="{escape(m["model"])}">{escape(m["name"])} '
        f"{meter(one, some)} {escape(left_of(one, some))}</label>"
        for m, one, some in _left(above)
    )
    left += "".join(
        f'<span class="model" title="The default for: {escape(steps)}">{escape(model)}</span>'
        for model, steps in above.unlimited
    )
    old = _limits_age(above, now)
    spent = f"<span>{old}</span>" if old else ""
    spent += "".join(f"<span>{escape(note)}</span>" for note in _notes(above))
    full = "yes" if above.held >= above.max_tickets else ""
    issues = "".join(
        f'<li data-text="{escape(one["text"])}"><b>{escape(one["text"])}.</b> {escape(one["fix"])}'
        f"{_to_setting(one)}</li>"
        for one in above.issues
    )
    late = "yes" if above.late else ""
    return (
        f'<p class="health" data-late="{late}">{_checked(above, now)}</p><ul class="issues">{issues}</ul><div'
        f' class="lights">{lights}</div><div class="limits">{left}{spent}</div><p class="held" data-full="{full}"'
        f' data-held="{above.held}" data-max="{above.max_tickets}">{_count(above)}</p>'
        f'<p class="working" data-now="{above.working}" data-max="{above.max_agents}">{_working(above)}</p>'
    )


def as_fragment(found: list[Card], now: float, halted: bool, above: Top | None = None) -> str:
    """What the served page fetches, to update itself in place."""
    before = _top_html(above or Top([], False, [], 0), now)
    updated, all_halted = time.strftime("%H:%M:%S", time.localtime(now)), "yes" if halted else ""
    return f'{before}<main data-updated="{updated}" data-halted="{all_halted}">{_columns(found, now, True)}</main>'


def as_html(found: list[Card], now: float, every: float) -> str:
    updated = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now))
    return (
        '<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">'
        "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'\">"
        f'<meta http-equiv="refresh" content="{max(1, round(every))}">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>Software Factory</title><style>{STYLE}</style></head><body>"
        "<header><h1>Software Factory</h1>"
        f"<p>Updated {updated}. An old time here means factory.board has stopped.</p></header>"
        f"<main>{_columns(found, now)}</main></body></html>\n"
    )


def _screen(text: str, message: str, typed: str) -> str:
    """The table cut to the window, then the last answer and the line being typed."""
    columns, rows = shutil.get_terminal_size()
    said = textwrap.wrap(clean(message), max(columns - 1, 20))[:3]
    lines = text.splitlines()
    room = max(rows - len(said) - 3, 3)
    if len(lines) > room:
        lines = [*lines[: room - 1], f"... {len(lines) - room + 1} more lines: make the window taller, or use --serve"]
    return "\x1b[H\x1b[2J" + "\n".join([*lines, "", *said, "> " + typed[-max(columns - 4, 1) :]])


def _type_and_watch(src: Sources, config: str, every: float) -> None:
    editor, message, text, due = LineEditor(), HELP, "", 0.0
    with keys() as read:
        while True:
            now = time.time()
            if now >= due:
                found = cards(src, now, logs_dir())
                width, due = shutil.get_terminal_size().columns, now + every
                text = as_text(found, now, width, bold=True, above=top(src, now, titled=True))
            print(_screen(text, message, editor.text), end="", flush=True)
            line = editor.feed(read(max(0.0, due - time.time())))
            if line:
                print(_screen(text, "Working on it...", line), end="", flush=True)
                message, due = run(config, line), 0.0


class Setup:
    """What factory.check last found, and which problems have lasted long enough to tell a person about."""

    def __init__(self, config: str, state: Path | None = None):
        self.config, self.state, self.running = config, state, version()
        self.names = check.used(config)
        self.issues: list[Issue] = []
        self.checked = self.holding = self.suspect = False
        self.since: dict[str, float] = {}
        self.looked = 0.0
        self.lock = threading.Lock()
        self.stopping = threading.Event()
        self.watcher = threading.Thread(target=self.watch, daemon=True)

    def look(self) -> str:
        """Check now. A slow check that began before another one that is done doesn't replace its result."""
        started = time.time()
        with suppress(OSError, ValueError, AttributeError, TypeError):
            services.adopt_tokens(load_config(self.config), factory_setup.env_file())
        names, issues = check.used(self.config), check.find(self.config)
        back = went_back.current(self.state) if self.state else None
        if back:
            issues.append(check.issue(back.said(), "Try a newer version with python3 -m factory update"))
        if version() != self.running:
            issues.append(
                check.issue(
                    "The factory's files changed while it was running",
                    "Restart it with python3 -m factory stop, then python3 -m factory. Only change the kit in a"
                    " worktree.",
                )
            )
        with self.lock:
            if started >= self.looked:
                self.names, self.issues, self.looked, self.checked = names, issues, started, True
        return f"Checked. {len(issues)} to fix." if issues else "Checked. The setup works."

    def confirm(self, above: Top, now: float) -> Top:
        """Hold each problem back until it has lasted CONFIRM_SECONDS: many go away by themselves."""
        self.since = {one["text"]: self.since.get(one["text"], now) for one in above.issues}
        shown = [one for one in above.issues if "setting" in one or now - self.since[one["text"]] >= CONFIRM_SECONDS]
        held = [one for one in above.issues if one not in shown]
        self.holding, self.suspect = bool(held), above.suspect

        def light(name: str) -> str:
            if any(name in one["stops"] for one in shown):
                return "bad"
            return "wait" if not self.checked or any(name in one["stops"] for one in held) else "ok"

        return replace(
            above,
            issues=shown,
            checking=bool(held) or not self.checked,
            late=above.late and not held,
            lights=[(name, light(name)) for name in self.names],
        )

    def _wait(self) -> float:
        if self.holding:
            return VERIFY_SECONDS
        broken = any(not check.warning(one) for one in self.issues)
        return RECHECK_SECONDS if broken or self.suspect else CHECK_SECONDS

    def watch(self) -> None:
        last, seen = 0.0, None
        while not self.stopping.is_set():
            changed = _try(lambda: Path(self.config).stat().st_mtime_ns, 0)
            if not self.checked or changed != seen or time.monotonic() - last >= self._wait():
                self.look()
                last, seen = time.monotonic(), changed
            self.stopping.wait(1)

    def stop(self) -> None:
        """End the watch before Python shuts down: a thread still writing to stderr then aborts the process.

        The wait has no limit of its own. The commands and requests a check makes have theirs.
        """
        self.stopping.set()
        self.watcher.join()


def _document(path: Path) -> str:
    return path.read_text(errors="replace")[:DOCUMENT_CHARS]


def _context(src: Sources, key: str, now: float) -> str | None:
    record = _try(lambda: read_record(src.state, key), {})
    if not record:
        return None
    card = _card(src, key, record, read_halt(src.control), last_events(src.state).get(key, {}), now)
    slow = _stalled(src, card, record, logs_dir(), now)
    folder = src.tickets / key
    documents = {name: _try(partial(_document, folder / name), "") for name in DOCUMENTS}
    had = record.get("had_sessions", [])
    talk = conversation(logs_dir(), {**record.get("sessions", {}), "chat": record.get("chat")}, had)
    waiting = _unread([event for _, event in inbox.pending(src.state, key)], awake(src.state, key))
    talk += [("You, not read yet", Message(event["at"], event["text"])) for event in waiting]
    closed_to = card.closed_to and f"You are driving. {card.closed_to}."
    if is_draft(key):
        closed_to = "It has no ticket yet, so say it in your conversation."
    mrs = [(f"{repo} {item.text}", item.url) for repo, items in card.repos.items() for item in items if item.mr]
    return context_html(
        Context(
            _name(card),
            f"{slow}. {card.note}" if slow else card.note,
            card.url,
            mrs,
            {name: text for name, text in documents.items() if text},
            talk,
            card.approve,
            closed_to,
            card.kind,
            LABELS.get(card.kind, ""),
            _doing(src, key, record, logs_dir()),
            choosing.told(record.get("worked", [])),
        )
    )


def make_board(src: Sources, config: str, port: int, every: float, practice: bool = False) -> tuple[LocalServer, str]:
    """(server, link) for the page with the text entries. `practice` marks it as the practice board, which can't
    start another."""
    setup = Setup(config, src.state)
    seen = _try(lambda: Path(config).stat().st_mtime_ns, 0)

    listed: dict[str, tuple[float, Things | None]] = {}

    def news(source: Source, now: float) -> str:
        """The unread rows of each page. A page's things are worked out again only every few seconds."""
        asks: dict[str, Callable[[], Things | None]] = {
            tab.name: partial(tab.things, source, now)
            for tab in board_tabs.shown(board_tabs.TABS, features.off(source.control))
            if tab.things
        }
        asks["recurring"] = partial(unread.suggestions_waiting, source.state)
        for name, ask in asks.items():
            if name not in listed or now - listed[name][0] >= THINGS_SECONDS:
                listed[name] = now, _try(ask, None)
        return json.dumps(unread.look(source.control, {name: things for name, (_, things) in listed.items()}))

    def views(asked: str) -> str | None:
        nonlocal src, seen
        now, changed = time.time(), _try(lambda: Path(config).stat().st_mtime_ns, 0)
        if changed != seen:
            seen, src = changed, _try(lambda: src.again(config), src)
        if asked == "cards":
            above = setup.confirm(top(src, now, setup=setup.issues, looked=setup.looked), now)
            if practice:
                above = replace(above, issues=[*above.issues, MADE_UP])
            return as_fragment(cards(src, now, logs_dir()), now, read_halt(src.control).all, above)
        if asked == "recurring":
            tasks = recurring.read_tasks(src.control)
            return recurring_html(
                tasks,
                recurring.items(src.state),
                {t["id"]: recurring.read_run(src.state, t["id"]) for t in tasks},
                {t["id"] for t in tasks if recurring.running(src.state, t["id"])},
                Scope.from_config(load_config(config).get("scope")).repos,
                now,
            )
        if asked == "unread":
            return news(Source(config, src.state, src.control, src.tickets), now)
        if asked == "done":
            return finished_html(finished(src.state))
        if asked == "ready":
            waiting = _ready(src)
            return ready_html(waiting["tickets"], waiting["at"], _problems(src))
        if asked == "models":
            return models_html(*_limited(src, now), now, catalog.kept(src.state)["models"], src.defaults)
        tabs = board_tabs.shown(board_tabs.TABS, features.off(src.control))
        extra = (
            {tab.name: tab.view for tab in tabs}
            | {name: view for one in tabs for name, view in one.views.items()}
            | {name: view for one in board_tabs.EXTRAS for name, view in one.views.items()}
        )
        what, _, key = asked.partition("/")
        if what == "terminal" and KEY.fullmatch(key):
            return json.dumps(terminals.status(key))
        if what in extra and (not key or KEY.fullmatch(key)):
            return extra[what](Source(config, src.state, src.control, src.tickets, key), now)
        return _context(src, key, now) if what == "context" and KEY.fullmatch(key) else None

    setup.watcher.start()
    atexit.register(setup.stop)
    if holder := key_holder.start(config, src.control):
        atexit.register(holder.close)
    running = version()

    def page(nonce: str) -> str:
        board_tabs.refresh()
        return live_page(STYLE, every, nonce, running, features.off(src.control), practice)

    terminals = Terminals(config, lambda *command: 0 if execute(config, list(command))[0] else 1)
    atexit.register(terminals.close_all)
    starts = None
    if not practice:
        starts = Practice()
        atexit.register(starts.stop)
    try:
        return make_server(port, config, page, views, setup.look, starts, terminals)
    except OSError as e:
        if port != PORT or e.errno != errno.EADDRINUSE:
            raise
        return make_server(0, config, page, views, setup.look, starts, terminals)


def add_open_option(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--open",
        action=argparse.BooleanOptionalAction,
        default="SSH_CONNECTION" not in os.environ,
        help="open the served page in your default browser (the default, except over SSH)",
    )


def _serve(src: Sources, config: str, port: int, every: float, show: bool, at: str = "") -> None:
    server, link = make_board(src, config, port, every)
    at = at or ("settings" if _try(lambda: needed.missing(load_config(config)), []) else "")
    link += f"#{at}" if at else ""
    print(
        f"Open {link}\nThe link works on this machine only, until you stop this. Keep it to yourself: whoever has "
        "it can send commands as you.",
        flush=True,
    )
    if show:
        webbrowser.open(link)
    with server:
        server.serve_forever()


def _show(src: Sources, page: Path | None, every: float, once: bool) -> None:
    while True:
        now = time.time()
        found = cards(src, now)
        if page:
            write_atomic(page, as_html(found, now, every))
        else:
            width = shutil.get_terminal_size().columns
            text = as_text(found, now, width, bold=sys.stdout.isatty(), above=top(src, now))
            print(text if once else f"\x1b[H\x1b[2J{text}", flush=True)
        if once:
            return
        time.sleep(every)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Show where all tracked work stands.")
    parser.add_argument("--config", default="factory.toml")
    how = parser.add_mutually_exclusive_group()
    how.add_argument("--html", nargs="?", const="", metavar="PATH", help="write a page to look at, with no text entry")
    how.add_argument(
        "--serve",
        nargs="?",
        const=PORT,
        type=int,
        metavar="PORT",
        help=f"serve the page with a text entry, to this machine only (port {PORT})",
    )
    add_open_option(parser)
    parser.add_argument("--at", default="", help="the page to open the board on, such as settings")
    parser.add_argument("--every", type=float, default=5, help="seconds between refreshes")
    parser.add_argument("--once", action="store_true", help="show it once and stop")
    args = parser.parse_args(argv)
    src = Sources.from_config(args.config)
    page = None if args.html is None else Path(args.html or page_path(src.state))
    if page:
        print(f"writing {page}", flush=True)
    try:
        if args.serve is not None:
            _serve(src, args.config, args.serve, args.every, args.open, args.at)
        elif page is None and not args.once and sys.stdin.isatty() and sys.stdout.isatty():
            _type_and_watch(src, args.config, args.every)
        else:
            _show(src, page, args.every, args.once or (page is None and not sys.stdout.isatty()))
    except KeyboardInterrupt:
        print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
