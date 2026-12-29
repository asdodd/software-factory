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
from datetime import datetime, timedelta
from datetime import time as clock
from pathlib import Path
from typing import Any, Literal, NotRequired, TypedDict, cast

from factory import environments, similar, turns
from factory.claims import claim_text
from factory.store import factory_id, locked, log_event, recurring_dir, recurring_tasks_path, write_atomic
from factory.tracker import CLAIMED, READY, Scope, ServiceError, TicketGone

PREFIX = "RECUR-"
OUTPUTS = {"suggest": "Suggestions", "branch": "Branches", "draft_mr": "Draft MRs"}
DELIVERIES = {"branch": "push the branch and open no MR", "mr": "open an MR", "draft": "open the MR as a draft"}
DAY = 86400
UNITS = {"hours": 3600, "days": DAY, "weeks": 7 * DAY}
DEFAULT_DAYS = 7
WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
MOST_EVERY = 1000
DEFAULT_OPEN = 5
MOST_OPEN = 20
ASK_CHARS = 2000
NAME_CHARS = 80
LABEL_CHARS = 60
TITLE_CHARS = 80
SAID_CHARS = 300
PLAN_CHARS = 4000
OLD_TASKS = ".before-schedules"


class Every(TypedDict):
    kind: Literal["every"]
    n: int
    unit: Literal["hours", "days", "weeks"]


class Weekly(TypedDict):
    kind: Literal["weekly"]
    days: list[int]
    at: str


class Manual(TypedDict):
    kind: Literal["manual"]


Schedule = Every | Weekly | Manual


class Task(TypedDict):
    id: str
    name: str
    ask: str
    repos: list[str]
    schedule: Schedule
    since: float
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
    found_as: NotRequired[str]
    trouble: NotRequired[str]
    source: NotRequired[str]
    tickets: NotRequired[dict[str, list]]
    made: NotRequired[str]
    things: NotRequired[list[str]]
    """The environment's things it is about, so that it is checked for a ticket before one is made."""
    held: NotRequired[bool]


class Run(TypedDict, total=False):
    last: float
    retry_at: float
    now: bool
    error: str
    failed_at: float
    found: int
    branch: str


def _read(path: Path) -> Any:
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        return None


def _saved(control: str | Path) -> list[dict]:
    return (_read(recurring_tasks_path(control)) or {}).get("tasks", [])


def _current(saved: dict) -> Task:
    """A task saved before schedules, in today's shape."""
    if "schedule" in saved:
        return cast(Task, saved)
    kept = dict(saved)
    every = Every(kind="every", n=kept.pop("every_days"), unit="days")
    return cast(Task, {**kept, "name": "", "schedule": every, "since": 0.0})


def read_tasks(control: str | Path) -> list[Task]:
    return [_current(one) for one in _saved(control)]


def _write_tasks(control: str | Path, tasks: list[Task]) -> None:
    """The first write over tasks of the old shape keeps one copy of that file, for going back."""
    path = recurring_tasks_path(control)
    kept = path.with_name(path.name + OLD_TASKS)
    if not kept.exists() and any("schedule" not in one for one in _saved(control)):
        write_atomic(kept, path.read_text())
    write_atomic(path, json.dumps({"tasks": tasks}, indent=2) + "\n")


def label(task: Task) -> str:
    start = " ".join(task["ask"].split())
    return task["name"] or (start if len(start) <= LABEL_CHARS else f"{start[:LABEL_CHARS].rstrip()}\u2026")


def describe(schedule: Schedule) -> str:
    if schedule["kind"] == "manual":
        return "Only on Run Now"
    if schedule["kind"] == "weekly":
        return f"{', '.join(WEEKDAYS[day] for day in schedule['days'])} at {schedule['at']}"
    one = schedule["unit"].removesuffix("s")
    return f"Every {one}" if schedule["n"] == 1 else f"Every {schedule['n']} {schedule['unit']}"


def next_run(task: Task, run: Run) -> float | None:
    """When the schedule next has it run: in the past when a run is due, None when only Run Now starts one."""
    schedule = task["schedule"]
    if schedule["kind"] == "manual":
        return None
    if schedule["kind"] == "every":
        return run.get("last", 0) + schedule["n"] * UNITS[schedule["unit"]]
    after = max(run.get("last", 0), task["since"])
    first = datetime.fromtimestamp(after).date()
    at = clock.fromisoformat(schedule["at"])
    times = (
        datetime.combine(day, at).timestamp()
        for day in (first + timedelta(days=n) for n in range(9))
        if day.weekday() in schedule["days"]
    )
    return next(one for one in times if one > after)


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
    at = next_run(task, run)
    return bool(run.get("now")) or (at is not None and at <= now)


def has_work(state: str | Path, task: Task, now: float) -> bool:
    run = read_run(state, task["id"])
    if not task["on"] or now < run.get("retry_at", 0):
        return False
    return unbuilt(state, task) is not None or due(state, task, now)


def clean_schedule(given: Any) -> Schedule:
    if not isinstance(given, dict):
        raise SystemExit("say when the task runs")
    kind = given.get("kind")
    if kind == "manual":
        return Manual(kind="manual")
    if kind == "every":
        typed = str(given.get("n", "")).strip()
        if not typed.isdecimal():
            raise SystemExit("how often is a whole number")
        n = int(typed)
        unit = given.get("unit")
        if not 1 <= n <= MOST_EVERY or unit not in UNITS:
            raise SystemExit(f"run it every 1 to {MOST_EVERY} hours, days or weeks")
        return Every(kind="every", n=n, unit=unit)
    if kind == "weekly":
        days, at = given.get("days"), str(given.get("at", ""))
        if not isinstance(days, list) or not days or not all(str(day) in tuple("0123456") for day in days):
            raise SystemExit("choose at least one day of the week")
        if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", at):
            raise SystemExit("give a time of day, such as 09:00")
        return Weekly(kind="weekly", days=sorted({int(day) for day in days}), at=at)
    raise SystemExit("a task runs every so often, on days of the week, or only on Run Now")


def clean_task(given: dict, repos: frozenset[str], before: Task | None = None) -> Task:
    """A task from what a person typed, checked."""
    merged = {
        "name": "",
        "schedule": {"kind": "every", "n": DEFAULT_DAYS, "unit": "days"},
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
    schedule = clean_schedule(merged["schedule"])
    try:
        most = int(merged["max_open"])
    except (TypeError, ValueError):
        raise SystemExit("how many may wait is a whole number") from None
    if not 1 <= most <= MOST_OPEN:
        raise SystemExit(f"let 1 to {MOST_OPEN} items wait")
    if merged["output"] not in OUTPUTS:
        raise SystemExit(f"output is one of {', '.join(OUTPUTS)}")
    return Task(
        id=before["id"] if before else f"t{secrets.token_hex(3)}",
        name=" ".join(str(merged["name"]).split())[:NAME_CHARS],
        ask=ask,
        repos=list(dict.fromkeys(named)),
        schedule=schedule,
        since=before["since"] if before and before["schedule"] == schedule else time.time(),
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
    tracked: Callable[[object, str], object] = lambda things, key: None
    """Hears that these things of an environment have the ticket `key`."""

    def task(self, task: str) -> Task:
        found = next((one for one in read_tasks(self.control) if one["id"] == task), None)
        if not found:
            raise SystemExit(f"there is no task {task}")
        return found

    def command(self, given: dict) -> str:
        do = given.pop("do", "")
        if do == "ticket":
            name = str(given.get("item", ""))
            if key := str(given.get("use") or ""):
                return self.use(name, key)
            if not given.get("anyway") and (said := self.similar(name)):
                return said
            return self.ticket(name, str(given.get("as", "")))
        with lock(self.state):
            tasks = read_tasks(self.control)
            if do == "add":
                tasks.append(clean_task(given, self.scope.repos))
                _write_tasks(self.control, tasks)
                return _added(tasks[-1])
            if do == "reword":
                return self._reword(str(given.get("item", "")), str(given.get("title", "")), str(given.get("plan", "")))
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
        raise SystemExit("recur does add, edit, remove, run, reword, ticket or dismiss")

    def _reword(self, name: str, title: str, plan: str) -> str:
        item = read_item(self.state, name)
        if item["state"] != "new":
            raise SystemExit("that item is already dealt with")
        if item.get("branch"):
            raise SystemExit("its branch is already built, so it can't be edited")
        if item.get("ticket"):
            raise SystemExit(f"ticket {item['ticket']} is being made for it, so it can't be edited")
        if running(self.state, name):
            raise SystemExit("its branch is being built now; edit it once that ends")
        title = " ".join(title.split())[:TITLE_CHARS]
        plan = plan.replace("\r\n", "\n").strip()[:PLAN_CHARS]
        if not title or not plan:
            raise SystemExit("a suggestion needs a title and a plan")
        if title != item["title"]:
            item.setdefault("found_as", item["title"])
        item.update({"title": title, "plan": plan})
        write_item(self.state, item)
        return "Saved."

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
        if item.get("trouble"):
            return "Dismissed. It comes back only if it happens again."
        return "Dismissed. It won't be suggested again."

    def similar(self, name: str) -> str:
        """The reply that lists the open tickets about the item's environment, or "" to go on and make its own."""
        item = read_item(self.state, name)
        if item["state"] != "new" or item.get("ticket") or not item.get("things"):
            return ""
        results = environments.latest(self.state).get("results", [])
        problem = similar.problem_of(item["things"], results, f"{item['title']} {item['plan'][:SAID_CHARS]}")
        return similar.reply(self.tracker, self.scope, problem) if problem else ""

    def use(self, name: str, key: str) -> str:
        """Keep the open ticket a person picked instead of making the item's. A built branch keeps the item."""
        with lock(self.state):
            item = read_item(self.state, name)
            if item["state"] != "new" or not item.get("things"):
                raise SystemExit("that item is already dealt with")
            try:
                ticket = self.tracker.get(key)
            except TicketGone as e:
                raise SystemExit(f"there is no ticket {key}") from e
            if ticket.closed or ticket.project not in self.scope.projects:
                raise SystemExit(f"{key} isn't an open ticket of your projects")
            self.tracked(item["things"], key)
            if item.get("branch"):
                return f"{key} is kept. The item stays for its branch: delete it if you don't need it."
            item.update({"state": "ticket", "ticket": key})
            write_item(self.state, item)
        log_event(self.state, "recurring", key, reason=f"picked for item {name}")
        return f"{key} is now shown as this problem's ticket."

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
        if item.get("things"):
            self.tracked(item["things"], key)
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
            item["ticket"] = self.tracker.create(project, item["title"], body)
            write_item(self.state, item)
        key = item["ticket"]
        ticket = self.tracker.get(key)
        if CLAIMED not in ticket.labels and READY not in ticket.labels:
            self.tracker.add_label(key, READY)
            self.tracker.assign(key, self.scope.user)
            self.tracker.comment(key, claim_text(self.scope.user, factory_id(self.state)))
        return key

    def promote_drafts(self, error: Callable[[str, Exception], object]) -> None:
        """A task set to draft MRs is a standing go-ahead: give each built branch its ticket."""
        drafting = {task["id"] for task in read_tasks(self.control) if task["output"] == "draft_mr"}
        for item in items(self.state):
            if item["task"] in drafting and item["state"] == "new" and (item.get("branch") or item.get("ticket")):
                if item.get("held"):
                    continue
                try:
                    if self.similar(item["id"]):
                        write_item(self.state, {**read_item(self.state, item["id"]), "held": True})
                        continue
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


def _added(task: Task) -> str:
    schedule = task["schedule"]
    if schedule["kind"] == "manual":
        return "Added. It runs when you press Run Now."
    if schedule["kind"] == "weekly":
        at = next_run(task, Run()) or 0
        return f"Added. It first runs {time.strftime('%a %Y-%m-%d %H:%M', time.localtime(at))}."
    return f"Added. It runs when an agent is free, then {describe(schedule).lower()}."


def forget_clones(root: Path, name: str) -> None:
    shutil.rmtree(root / "worktrees" / name, ignore_errors=True)
