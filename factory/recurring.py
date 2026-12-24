"""Recurring tasks: work a person asks to have looked at every so often.

The tasks are the person's own, in recurring.json in the control folder, which agents only read. What the runs
find is one file each under state/recurring/items. factory.recurring_run does the runs. A ticket is made only
when the person asks for one, or for a task set to draft MRs.
"""

import json
import re
import secrets
import shutil
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NotRequired, TypedDict

from factory import turns
from factory.claims import CLAIM
from factory.store import locked, log_event, recurring_dir, recurring_tasks_path, write_atomic
from factory.tracker import CLAIMED, READY, Scope, ServiceError

PREFIX = "RECUR-"
OUTPUTS = {"suggest": "Suggestions", "branch": "Branches", "draft_mr": "Draft MRs"}
DELIVERIES = {"branch": "push the branch and open no MR", "mr": "open an MR", "draft": "open the MR as a draft"}
DAY = 86400
DEFAULT_DAYS = 7
DEFAULT_OPEN = 5
MOST_OPEN = 20
ASK_CHARS = 2000


class Task(TypedDict):
    id: str
    ask: str
    repos: list[str]
    every_days: int
    output: str
    max_open: int
    on: bool


class Item(TypedDict):
    id: str
    task: str
    repo: str
    title: str
    plan: str
    state: str
    at: float
    branch: NotRequired[str]
    compare: NotRequired[str]
    ticket: NotRequired[str]
    tries: NotRequired[int]
    error: NotRequired[str]


class Run(TypedDict, total=False):
    last: float
    retry_at: float
    now: bool
    error: str


def _read(path: Path) -> Any:
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        return None


def read_tasks(control: str | Path) -> list[Task]:
    return (_read(recurring_tasks_path(control)) or {}).get("tasks", [])


def _write_tasks(control: str | Path, tasks: list[Task]) -> None:
    write_atomic(recurring_tasks_path(control), json.dumps({"tasks": tasks}, indent=2) + "\n")


def lock(state: str | Path) -> Any:
    """Held by whoever changes the tasks, the items or the runs."""
    return locked(recurring_dir(state, "lock"))


def running_lock(state: str | Path, task: str) -> Any:
    """Held for as long as the task's run lives; False when it already does."""
    return locked(recurring_dir(state, "running") / f"{task}.lock", wait=False)


def running(state: str | Path, task: str) -> bool:
    with running_lock(state, task) as mine:
        return not mine


def items(state: str | Path) -> list[Item]:
    found = [_read(path) for path in recurring_dir(state, "items").glob("[!.]*.json")]
    return sorted((one for one in found if one), key=lambda one: (one["at"], one["id"]))


def read_item(state: str | Path, item: str) -> Item:
    found = _read(recurring_dir(state, "items") / f"{item}.json") if re.fullmatch(r"\w+", item) else None
    if not found:
        raise SystemExit(f"there is no item {item}")
    return found


def write_item(state: str | Path, item: Item) -> None:
    write_atomic(recurring_dir(state, "items") / f"{item['id']}.json", json.dumps(item) + "\n")


def read_run(state: str | Path, task: str) -> Run:
    return _read(recurring_dir(state, "runs") / f"{task}.json") or Run()


def write_run(state: str | Path, task: str, run: Run) -> None:
    write_atomic(recurring_dir(state, "runs") / f"{task}.json", json.dumps(run) + "\n")


def delivery(state: str | Path, key: str) -> str:
    """What the person chose for a ticket made from a recurring task, or "" for any other ticket."""
    found = _read(recurring_dir(state, "delivery") / f"{key}.json")
    return found["delivery"] if found else ""


def open_items(state: str | Path, task: str) -> list[Item]:
    return [one for one in items(state) if one["task"] == task and one["state"] == "new"]


def unbuilt(state: str | Path, task: Task) -> Item | None:
    """The next item this task still has to build a branch for."""
    if task["output"] == "suggest":
        return None
    return next(
        (
            one
            for one in open_items(state, task["id"])
            if not one.get("branch") and not one.get("ticket") and one.get("tries", 0) < 2
        ),
        None,
    )


def due(state: str | Path, task: Task, now: float) -> bool:
    run = read_run(state, task["id"])
    if len(open_items(state, task["id"])) >= task["max_open"]:
        return False
    return bool(run.get("now")) or now - run.get("last", 0) >= task["every_days"] * DAY


def has_work(state: str | Path, task: Task, now: float) -> bool:
    run = read_run(state, task["id"])
    if not task["on"] or now < run.get("retry_at", 0):
        return False
    return unbuilt(state, task) is not None or due(state, task, now)


def clean_task(given: dict, repos: frozenset[str], before: Task | None = None) -> Task:
    """A task from what a person typed, checked."""
    merged = {
        "every_days": DEFAULT_DAYS,
        "output": "suggest",
        "max_open": DEFAULT_OPEN,
        "on": True,
        **(before or {}),
        **given,
    }
    ask = str(merged.get("ask", "")).strip()[:ASK_CHARS]
    named = merged.get("repos", [])
    named = [x for x in re.split(r"[,\s]+", named) if x] if isinstance(named, str) else [str(x) for x in named]
    if not ask:
        raise SystemExit("say what the task should look for")
    if not named or not set(named) <= repos:
        raise SystemExit(f"the repos must be among: {', '.join(sorted(repos))}")
    try:
        every, most = int(merged["every_days"]), int(merged["max_open"])
    except (TypeError, ValueError):
        raise SystemExit("how often and how many are whole numbers") from None
    if every < 1 or not 1 <= most <= MOST_OPEN:
        raise SystemExit(f"run it every 1 day or more, with 1 to {MOST_OPEN} items waiting")
    if merged["output"] not in OUTPUTS:
        raise SystemExit(f"output is one of {', '.join(OUTPUTS)}")
    return Task(
        id=before["id"] if before else f"t{secrets.token_hex(3)}",
        ask=ask,
        repos=list(dict.fromkeys(named)),
        every_days=every,
        output=merged["output"],
        max_open=most,
        on=bool(merged["on"]),
    )


@dataclass
class Desk:
    """What the supervisor does for recurring tasks: a person's commands, and each pass."""

    state: Path
    control: Path
    scope: Scope
    tracker: Any
    claim: Callable[[str], None]

    def task(self, task: str) -> Task:
        found = next((one for one in read_tasks(self.control) if one["id"] == task), None)
        if not found:
            raise SystemExit(f"there is no task {task}")
        return found

    def command(self, given: dict) -> str:
        do = given.pop("do", "")
        if do == "ticket":
            return self.ticket(str(given.get("item", "")), str(given.get("as", "")))
        with lock(self.state):
            tasks = read_tasks(self.control)
            if do == "add":
                tasks.append(clean_task(given, self.scope.repos))
                _write_tasks(self.control, tasks)
                return f"Added. It runs when an agent is free, then every {tasks[-1]['every_days']} days."
            if do == "dismiss":
                return self._dismiss(str(given.get("item", "")))
            task = self.task(str(given.pop("id", "")))
            place = tasks.index(task)
            if do == "edit":
                tasks[place] = clean_task(given, self.scope.repos, task)
                _write_tasks(self.control, tasks)
                return "Saved."
            if do == "remove":
                del tasks[place]
                _write_tasks(self.control, tasks)
                return "Removed. What it found stays until you dismiss it."
            if do == "run":
                if not task["on"]:
                    raise SystemExit("It is paused. Resume it, then run it.")
                write_run(self.state, task["id"], {**read_run(self.state, task["id"]), "now": True, "retry_at": 0})
                if len(open_items(self.state, task["id"])) >= task["max_open"]:
                    return f"It will run once fewer than {task['max_open']} of its items wait for you."
                return "It runs when an agent is free."
        raise SystemExit("recur does add, edit, remove, run, ticket or dismiss")

    def _dismiss(self, name: str) -> str:
        item = read_item(self.state, name)
        if item["state"] != "new":
            raise SystemExit("that item is already dealt with")
        if item.get("ticket"):
            raise SystemExit(f"it already has ticket {item['ticket']}")
        if item.get("branch"):
            self.tracker.delete_branch(item["repo"], item["branch"])
        item.update({"state": "dismissed", "branch": "", "compare": ""})
        write_item(self.state, item)
        return "Dismissed. It won't be suggested again."

    def ticket(self, name: str, wanted: str) -> str:
        """Make the item's ticket, move its branch to ai/<ticket> and claim it. Safe to run again after a failure."""
        if wanted not in DELIVERIES:
            raise SystemExit(f"--as is one of {', '.join(DELIVERIES)}")
        with lock(self.state):
            item = read_item(self.state, name)
            if item["state"] != "new":
                raise SystemExit("that item is already dealt with")
            key = self._ticket_for(item)
            write_atomic(recurring_dir(self.state, "delivery") / f"{key}.json", json.dumps({"delivery": wanted}) + "\n")
            if item.get("branch"):
                self.tracker.move_branch(item["repo"], item["branch"], f"ai/{key}")
            item.update({"state": "ticket", "branch": "", "compare": ""})
            write_item(self.state, item)
        log_event(self.state, "recurring", key, reason=f"ticket made from item {name}")
        try:
            self.claim(key)
        except (SystemExit, ServiceError) as e:
            return f"Made {key}. But it isn't claimed yet, and waits in Up Next: {e}"
        return f"Made {key} and claimed it."

    def _ticket_for(self, item: Item) -> str:
        """The item's ticket, ready for the factory. Its key is saved as soon as there is one."""
        if not item.get("ticket"):
            projects = sorted(self.scope.projects)
            project = item["repo"] if item["repo"] in projects else projects[0]
            body = (
                f"{item['plan']}\n\nRepo: {item['repo']}\n\nFrom a recurring task, made at {self.scope.user}'s request."
            )
            item["ticket"] = self.tracker.create(project, item["repo"], item["title"], body)
            write_item(self.state, item)
        key = item["ticket"]
        ticket = self.tracker.get(key)
        if CLAIMED not in ticket.labels and READY not in ticket.labels:
            self.tracker.add_label(key, READY)
            self.tracker.assign(key, self.scope.user)
            self.tracker.comment(key, f"{CLAIM} {self.scope.user}'s factory agent is taking this ticket.")
        return key

    def promote_drafts(self, error: Callable[[str, Exception], object]) -> None:
        """A task set to draft MRs is a standing go-ahead: give each built branch its ticket."""
        drafting = {task["id"] for task in read_tasks(self.control) if task["output"] == "draft_mr"}
        for item in items(self.state):
            if item["task"] in drafting and item["state"] == "new" and (item.get("branch") or item.get("ticket")):
                try:
                    self.ticket(item["id"], "draft")
                except (Exception, SystemExit) as e:
                    error(f"making a ticket for item {item['id']}", RuntimeError(str(e)))

    def sweep(self, error: Callable[[str, Exception], object]) -> None:
        """Delete a branch whose build ended after its item was dismissed or given a ticket."""
        with lock(self.state):
            for item in items(self.state):
                if item["state"] != "new" and item.get("branch"):
                    try:
                        self.tracker.delete_branch(item["repo"], item["branch"])
                    except Exception as e:
                        error(f"deleting {item['branch']}", e)
                        continue
                    write_item(self.state, {**item, "branch": ""})

    def tend(self, halted: Callable[[list[str]], bool], launcher: Any, now: float | None = None) -> None:
        """Start the runs that have work, one a task, and end those a halt covers."""
        now = time.time() if now is None else now
        for task in read_tasks(self.control):
            key, alive = PREFIX + task["id"], running(self.state, task["id"])
            if halted(task["repos"]):
                if alive:
                    launcher.stop(key)
            elif not alive and has_work(self.state, task, now) and not turns.line(self.state, now):
                launcher.start(key)


def forget_clones(root: Path, name: str) -> None:
    shutil.rmtree(root / "worktrees" / name, ignore_errors=True)
