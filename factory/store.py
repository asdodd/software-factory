"""Every file the factory keeps under state_dir and control_dir: where it is, and what is in it.

The supervisor, the agents' runners, the hook and the board are separate
processes that share nothing but these files. So a file's place is named only
here, and its fields are listed only here. tests/test_store.py fails when
another module builds a path in state_dir or uses a field that isn't listed.
"""

import copy
import fcntl
import json
import os
import re
import secrets
import socket
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, NotRequired, TypedDict

from factory.tracker import UNRANKED

LOG_TAIL = 256 * 1024
FILES = "[!.]*.json"


class Record(TypedDict, total=False):
    """A tracked ticket: sessions/<KEY>.json. The supervisor, its runner and the hook all change it."""

    key: str
    repos: list[str]
    untracked: list[str]
    branches: list[str]
    """The branches the ticket names, of those [code.targets] lists."""
    clones: dict[str, str]
    branch: str | None
    started: float
    heartbeat: float
    restarts: int
    restarted: float
    halted: bool
    stopped: str
    asked: str
    said_ready: bool
    unread: bool
    told_fields: bool
    driver: str
    chat: str
    requested: bool
    taken_back: bool
    told: float
    sessions: dict[str, str]
    had_sessions: list[list[str]]
    waiting: str
    mrs: str | None
    ci: str | None
    in_ci: bool
    conflict: bool
    reviews: int
    major: bool
    unreviewed: bool
    review_due: bool
    """A person took the ticket over before a review that was running or queued was done."""
    person_worked: bool
    """A person had the ticket since the last review that was done."""
    auto_wakes: int
    failures: int
    last_error: str
    no_verdict: bool
    review: dict
    unposted: dict[str, str]
    uncovered: list[str]
    last_exit: int
    last_wake: float
    retry_at: float
    queued: float
    wants: str
    wrapping: float
    wrapped: bool
    worked: list["Worked"]
    models_told: dict[str, str]


class Worked(TypedDict):
    """The model and effort that did a step of a ticket, and why when it wasn't the default."""

    step: str
    model: str
    effort: str
    why: str


class SeenMR(TypedDict, total=False):
    """One MR in a ticket's Watch."""

    sha: str
    since: float
    state: str
    url: str
    ci: str
    queued: bool
    next_ci: float
    progress: list[dict]
    failed_run: str
    learned_run: str
    conflict: bool
    checking: bool
    next_conflict: float
    told: bool
    behind: str
    ci_files: bool | None


class SeenBranch(TypedDict):
    """One pushed branch without an MR in a ticket's Watch."""

    conflict: bool
    next_conflict: float


class Watch(TypedDict, total=False):
    """What the supervisor last saw of a ticket: watch/<KEY>.json."""

    next_poll: float
    polled: float
    since: float
    seen: list[str]
    text: str
    url: str
    title: str
    status: str
    priority: str
    rank: int
    branches: dict[str, str]
    unopened: dict[str, SeenBranch]
    mrs: dict[str, SeenMR]


class Kept(TypedDict):
    """Something Clean Up left. `computer` is empty for what is on the code host."""

    what: str
    computer: str
    why: str


MERGED = "merged and closed"
MERGED_OPEN = "merged, and left open for a person to close"


class Finished(TypedDict):
    """A closed ticket: done/<KEY>.json for good, and cleanup/<KEY>.json until a person has cleaned up."""

    key: str
    at: float
    reason: str
    url: str
    title: str
    priority: str
    rank: int
    repos: list[str]
    branch: str
    mrs: dict[str, str]
    clones: NotRequired[dict[str, str]]
    todo: NotRequired[list[str]]
    kept: NotRequired[list[Kept]]
    models: NotRequired[list[str]]
    deleting: NotRequired[list[str]]


class Problem(TypedDict):
    """Something that went wrong in a pass, with one ticket or, without a key, with all of them."""

    key: str
    text: str
    service: str
    since: float


class Health(TypedDict):
    """The last pass: health.json."""

    at: float
    problems: list[Problem]


class Waiting(TypedDict):
    """A ready ticket."""

    key: str
    title: str
    priority: str
    rank: int
    status: str
    url: str
    repos: list[str]
    created: float
    waits_for: list[str]
    text: NotRequired[str]


class LeftOut(TypedDict):
    """A ready ticket that isn't listed."""

    key: str
    title: str
    url: str
    why: str


class Part(TypedDict):
    """A thing on a board page: the version of it that was seen, and whether a person read that."""

    v: str | list[float]
    read: bool


class Listing(TypedDict):
    """One page's unread state: the parts of each row, and each part."""

    rows: dict[str, list[str]]
    parts: dict[str, Part]


class UpNext(TypedDict):
    """The ready tickets, most urgent first: up-next.json."""

    at: float
    auto: bool
    tickets: list[Waiting]
    left_out: NotRequired[list[LeftOut]]


class ModelLimit(TypedDict):
    """How much of one thing, such as requests or input tokens, a model allows. `left` is None when nobody said."""

    unit: str
    per: str
    limit: int
    left: int | None
    percent: NotRequired[bool]
    resets: NotRequired[float]


class Model(TypedDict):
    """A model we can use. `chosen` ones are on the dashboard; `shares` use up the same limits.

    `at` is when the numbers are from, if that is not when the provider was asked. `note` says why there are none.
    """

    model: str
    name: str
    chosen: bool
    shares: list[str]
    limits: list[ModelLimit]
    at: NotRequired[float]
    note: NotRequired[str]


class Limits(TypedDict):
    """The models we can use and their limits: limits.json."""

    at: float
    models: list[Model]


class Window(TypedDict):
    used: float
    resets: float


class Usage(TypedDict):
    """The percent used of each of a Claude subscription's limits: claude-usage.json in control_dir."""

    at: float
    windows: dict[str, Window]


@dataclass
class Halt:
    """What a person halted: halt.json in control_dir."""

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
        return (
            f"the repo {repo} is halted. To resume it: python3 -m factory.supervisor resume --repo {repo}"
            if repo
            else ""
        )

    def covers(self, key: str, repos: tuple[str, ...] | list[str]) -> bool:
        return bool(self.why(key, repos))


def write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(text)
    tmp.rename(path)


def monitoring_set_up_path(state_dir: str | Path) -> Path:
    """There once Set Up Monitoring With Agent has saved something."""
    return Path(state_dir) / "monitoring-set-up"


def signed_out_path(state_dir: str | Path) -> Path:
    return Path(state_dir) / "signed-out.json"


def found_path(state_dir: str | Path) -> Path:
    return Path(state_dir) / "found.json"


def record_path(state_dir: str | Path, key: str) -> Path:
    return Path(state_dir) / "sessions" / f"{key}.json"


def cleanup_path(state_dir: str | Path, key: str) -> Path:
    return Path(state_dir) / "cleanup" / f"{key}.json"


def done_path(state_dir: str | Path, key: str) -> Path:
    return Path(state_dir) / "done" / f"{key}.json"


def watch_path(state_dir: str | Path, key: str) -> Path:
    return Path(state_dir) / "watch" / f"{key}.json"


def heads_path(state_dir: str | Path) -> Path:
    return Path(state_dir) / "heads.json"


def mirror_path(state_dir: str | Path, repo: str) -> Path:
    """The factory's own bare copy of a repo, to check branches for conflicts in."""
    return Path(state_dir) / "mirrors" / f"{repo}.git"


def health_path(state_dir: str | Path) -> Path:
    return Path(state_dir) / "health.json"


def up_next_path(state_dir: str | Path) -> Path:
    return Path(state_dir) / "up-next.json"


def investigate_path(state_dir: str | Path) -> Path:
    return Path(state_dir) / "investigate.json"


def closed_todos_path(state_dir: str | Path) -> Path:
    """The to-dos that have an MR which takes them out of their file."""
    return Path(state_dir) / "closed-todos.json"


def setup_chat_path(state_dir: str | Path, topic: str = "settings") -> Path:
    """The conversation in which an agent fills in Settings, or another topic of factory.setup_chat."""
    return Path(state_dir) / f"{topic}-chat.json"


def limits_path(state_dir: str | Path) -> Path:
    return Path(state_dir) / "limits.json"


def catalog_path(state_dir: str | Path) -> Path:
    return Path(state_dir) / "models.json"


def team_path(control_dir: str | Path) -> Path:
    """The last good copy of the team's settings, and what factory.team_look found when it last read them."""
    return Path(control_dir) / "team.json"


def team_clone_dir(control_dir: str | Path) -> Path:
    """Where the git repo of the team file is fetched to."""
    return Path(control_dir) / "team.git"


def features_off_path(control_dir: str | Path) -> Path:
    return Path(control_dir) / "features-off.json"


def environments_dir(state_dir: str | Path) -> Path:
    """Its files are factory.environments'."""
    return Path(state_dir) / "environments"


def environment_keys_dir(control_dir: str | Path) -> Path:
    """Its files are factory.env_keys' and factory.keeper's. None holds the value of a key."""
    return Path(control_dir) / "environment-keys"


def operations_path(state_dir: str | Path) -> Path:
    """The conversation that checks operations. Its file is factory.ops'."""
    return Path(state_dir) / "operations.json"


def notes_path(state_dir: str | Path) -> Path:
    """The lessons asked for on How Does This Work?, a file each. Its files are factory.teaching's."""
    return Path(state_dir) / "notes"


def suggestions_path(control_dir: str | Path) -> Path:
    return Path(control_dir) / "suggestions.json"


def unread_path(control_dir: str | Path) -> Path:
    return Path(control_dir) / "unread.json"


def claim_until_path(control_dir: str | Path) -> Path:
    return Path(control_dir) / "claim-until.json"


def line_up_path(control_dir: str | Path) -> Path:
    return Path(control_dir) / "line-up.json"


def naps_path(state_dir: str | Path) -> Path:
    return Path(state_dir) / "naps.json"


def kit_head_path(state_dir: str | Path) -> Path:
    return Path(state_dir) / "kit-head"


def halt_path(control_dir: str | Path) -> Path:
    return Path(control_dir) / "halt.json"


def usage_path(control_dir: str | Path) -> Path:
    return Path(control_dir) / "claude-usage.json"


def events_path(state_dir: str | Path) -> Path:
    return Path(state_dir) / "events.jsonl"


def inbox_dir(state_dir: str | Path, key: str) -> Path:
    """Its files are factory.inbox's."""
    return Path(state_dir) / "inbox" / key


def ci_dir(state_dir: str | Path) -> Path:
    """Its files are factory.ci's."""
    return Path(state_dir) / "ci"


def local_dir(state_dir: str | Path) -> Path:
    """Its files are factory.local's."""
    return Path(state_dir) / "local"


def went_back_path(state_dir: str | Path) -> Path:
    """The file is factory.went_back's."""
    return local_dir(state_dir) / "went-back.json"


def terminal_path(state_dir: str | Path, key: str) -> Path:
    """Locked while a person has the session open in a terminal."""
    return Path(state_dir) / "terminals" / f"{key}.lock"


def awake_path(state_dir: str | Path, key: str) -> Path:
    """The lock is factory.driver's."""
    return Path(state_dir) / "awake" / f"{key}.lock"


def slots_dir(state_dir: str | Path, model: str | None = None) -> Path:
    """The lock files of the agents that may be awake at once: all of them, or those on one model."""
    every = Path(state_dir) / "slots"
    return every if model is None else every / f"model-{re.sub(r'[^A-Za-z0-9.-]', '_', model)}"


def alerts_path(state_dir: str | Path) -> Path:
    """The file is factory.alerts's."""
    return Path(state_dir) / "alerts.json"


def finding_path(state_dir: str | Path, name: str) -> Path:
    return Path(state_dir) / "findings" / f"{name}.md"


def page_path(state_dir: str | Path) -> Path:
    """The page `factory.board --html` keeps up to date."""
    return Path(state_dir) / "board.html"


def recurring_tasks_path(control_dir: str | Path) -> Path:
    return Path(control_dir) / "recurring.json"


def recurring_dir(state_dir: str | Path, what: str) -> Path:
    """What factory.recurring keeps: its items, runs, delivery choices and locks."""
    return Path(state_dir) / "recurring" / what


def lessons_dir(state_dir: str | Path) -> Path:
    """Its files are factory.lessons'."""
    return Path(state_dir) / "lessons"


def plans_dir(control_dir: str | Path) -> Path:
    """Its files are factory.plans'."""
    return Path(control_dir) / "plans"


def explore_path(state_dir: str | Path, plan: str) -> Path:
    """What an agent was asked, or suggests, about one plan."""
    return Path(state_dir) / "plans" / f"{plan}.json"


def freed_path(state_dir: str | Path) -> Path:
    """Touched when an agent's turn ends, so that the ones in line look again at once."""
    return slots_dir(state_dir) / "freed"


def halting(control_dir: str | Path, wait: bool = True) -> Any:
    """The lock that lets one process at a time stop or restart agents to match the halt flag."""
    return locked(Path(control_dir) / "halt.lock", wait)


def turn_lock(state_dir: str | Path) -> Any:
    """The lock that lets one runner at a time see whose turn it is."""
    return locked(slots_dir(state_dir) / "turn.lock")


@contextmanager
def locked(path: Path, wait: bool = True) -> Iterator[bool]:
    """Hold the lock. Without wait, False when another process holds it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX if wait else fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
        else:
            yield True


def sign_in_try(state_dir: str | Path) -> Any:
    """The lock that lets one run at a time try a signed-out program."""
    return locked(Path(state_dir) / "sign-in.lock", wait=False)


def one_pass(state_dir: str | Path, wait: bool = True) -> Any:
    """The lock that lets one pass, claim, release or handover at a time change what is tracked."""
    return locked(Path(state_dir) / "reconcile.lock", wait)


def tracked(state_dir: str | Path) -> list[str]:
    """Every ticket that has a record, readable or not."""
    return sorted(path.stem for path in (Path(state_dir) / "sessions").glob(FILES))


def read_record(state_dir: str | Path, key: str) -> dict:
    """The ticket's Record, or an empty one when it isn't tracked."""
    path = record_path(state_dir, key)
    try:
        record = json.loads(path.read_text())
    except FileNotFoundError:
        return {}
    except ValueError as e:
        raise ValueError(f"{path} is damaged: {e}") from e
    if not isinstance(record, dict):
        raise ValueError(f"{path} is damaged: it holds no record")
    return record


def _keep_sessions(record: dict, before: dict) -> None:
    """List every session the ticket has had, so that a new one doesn't hide what an earlier one said."""
    kept = list(record.get("had_sessions") or before.get("had_sessions") or [])
    for one in (before, record):
        sessions = one.get("sessions")
        now = {"chat": one.get("chat"), **(sessions if isinstance(sessions, dict) else {})}
        for role, session in now.items():
            if isinstance(session, str) and [role, session] not in kept:
                kept.append([role, session])
    if kept:
        record["had_sessions"] = kept


def write_record(state_dir: str | Path, key: str, record: dict) -> None:
    path = record_path(state_dir, key)
    with locked(path.with_suffix(".lock")):
        try:
            before = read_record(state_dir, key)
        except ValueError:
            before = {}
        _keep_sessions(record, before)
        write_atomic(path, json.dumps(record) + "\n")


def update_record(state_dir: str | Path, key: str, change: Callable[[dict], object]) -> dict:
    """Apply change to a record that still exists. A deleted record stays deleted."""
    path = record_path(state_dir, key)
    with locked(path.with_suffix(".lock")):
        record = read_record(state_dir, key)
        if record:
            before = copy.deepcopy(record)
            change(record)
            _keep_sessions(record, before)
            write_atomic(path, json.dumps(record) + "\n")
        return record


def delete_record(state_dir: str | Path, key: str) -> None:
    path = record_path(state_dir, key)
    with locked(path.with_suffix(".lock")):
        path.unlink(missing_ok=True)


def read_watch(state_dir: str | Path, key: str) -> dict:
    """The ticket's Watch, or an empty one before its first poll."""
    path = watch_path(state_dir, key)
    return json.loads(path.read_text()) if path.exists() else {}


def write_watch(state_dir: str | Path, key: str, watch: dict) -> None:
    write_atomic(watch_path(state_dir, key), json.dumps(watch))


def delete_watch(state_dir: str | Path, key: str) -> None:
    watch_path(state_dir, key).unlink(missing_ok=True)


def read_heads(state_dir: str | Path) -> dict[str, str]:
    """The newest commit last seen on each repo's main branch."""
    path = heads_path(state_dir)
    return json.loads(path.read_text()) if path.exists() else {}


def write_heads(state_dir: str | Path, heads: dict[str, str]) -> None:
    write_atomic(heads_path(state_dir), json.dumps(heads))


def write_done(state_dir: str | Path, task: Finished) -> None:
    write_atomic(done_path(state_dir, task["key"]), json.dumps(task))


def write_finished(state_dir: str | Path, task: Finished) -> None:
    write_done(state_dir, task)
    write_atomic(cleanup_path(state_dir, task["key"]), json.dumps(task))


def _finished(path: Path) -> Finished:
    raw = json.loads(path.read_text())
    task = Finished(
        key=path.stem,
        at=float(raw["at"]),
        reason=str(raw["reason"]),
        url=str(raw.get("url", "")),
        title=str(raw.get("title", "")),
        priority=str(raw.get("priority", "")),
        rank=int(raw.get("rank", UNRANKED)),
        repos=list(raw.get("repos", [])),
        branch=str(raw.get("branch", f"ai/{path.stem}")),
        mrs=dict(raw["mrs"]),
    )
    if "clones" in raw:
        task["clones"] = dict(raw["clones"])
    if "todo" in raw:
        task["todo"] = [str(point) for point in raw["todo"]]
    if "kept" in raw:
        task["kept"] = [Kept(what=str(k["what"]), computer=str(k["computer"]), why=str(k["why"])) for k in raw["kept"]]
    if "models" in raw:
        task["models"] = [str(one) for one in raw["models"]]
    if "deleting" in raw:
        task["deleting"] = [str(one) for one in raw["deleting"]]
    return task


def finished(state_dir: str | Path) -> list[Finished]:
    """Every ticket that was closed while the factory tracked it, the newest first. A damaged one is left out."""
    found = {}
    for folder in ("cleanup", "done"):
        for path in (Path(state_dir) / folder).glob(FILES):
            try:
                found[path.stem] = _finished(path)
            except (OSError, ValueError, TypeError, KeyError):
                continue
    return sorted(found.values(), key=lambda task: -task["at"])


def save_cleanup(state_dir: str | Path, task: Finished) -> None:
    write_atomic(cleanup_path(state_dir, task["key"]), json.dumps(task))


def keep_label_set(state_dir: str | Path, name: str, usual: str) -> None:
    """Refuse another set of labels while tickets are held: each would look as if a person had taken its label off."""
    path = Path(state_dir) / "label-set"
    before = path.read_text().strip() if path.exists() else usual
    if name == before:
        return
    if held := tracked(state_dir):
        raise SystemExit(f"[tickets] labels was {before} when {', '.join(held)} was claimed. Release it first")
    write_atomic(path, name)


def factory_id(state_dir: str | Path) -> str:
    """A random number that tells this factory from others of the same person. Claims show it, so it names nothing."""
    path = Path(state_dir) / "factory-id"
    if not path.exists():
        with locked(path.with_name("factory-id.lock")):
            if not path.exists():
                write_atomic(path, secrets.token_hex(4))
    return path.read_text().strip()


def computer() -> str:
    """This computer's name, as the clean-up lists give it."""
    return socket.gethostname().split(".")[0]


def left_to_do(path: Path) -> list[str]:
    """The points an agent left in CLEANUP.md."""
    try:
        text = path.read_text(errors="replace")
    except OSError:
        return []
    lines = [line.strip() for line in text.splitlines()]
    return [line[2:].removeprefix("[ ] ") for line in lines if line[:2] in ("- ", "* ") and line[2:].strip()]


def to_clean_up(state_dir: str | Path) -> list[str]:
    return sorted(path.stem for path in (Path(state_dir) / "cleanup").glob(FILES))


def read_cleanup(state_dir: str | Path, key: str) -> Finished:
    return _finished(cleanup_path(state_dir, key))


def cleaned_up(state_dir: str | Path, key: str) -> bool:
    """Drop the ticket's cleanup task. False when it has none."""
    path = cleanup_path(state_dir, key)
    found = path.exists()
    path.unlink(missing_ok=True)
    return found


def _read(path: Path) -> dict:
    """A file every pass writes again. One that is missing or damaged counts as not written yet."""
    try:
        found = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def read_health(state_dir: str | Path) -> Health:
    raw = _read(health_path(state_dir))
    return Health(
        at=raw.get("at", 0),
        problems=[
            Problem(key=p.get("key", ""), text=p.get("text", ""), service=p.get("service", ""), since=p.get("since", 0))
            for p in raw.get("problems", [])
        ],
    )


def write_health(state_dir: str | Path, health: Health) -> None:
    write_atomic(health_path(state_dir), json.dumps(health))


def read_up_next(state_dir: str | Path) -> UpNext:
    raw = _read(up_next_path(state_dir))
    found = UpNext(
        at=raw.get("at", 0),
        auto=raw.get("auto", False),
        tickets=[
            Waiting(
                key=t["key"],
                title=t.get("title", ""),
                priority=t.get("priority", ""),
                rank=t.get("rank", UNRANKED),
                status=t.get("status", ""),
                url=t.get("url", ""),
                repos=t.get("repos", []),
                created=t.get("created", 0),
                waits_for=t.get("waits_for", []),
            )
            for t in raw.get("tickets", [])
        ],
    )
    for ticket, t in zip(found["tickets"], raw.get("tickets", []), strict=True):
        if "text" in t:
            ticket["text"] = t["text"]
    if "left_out" in raw:
        found["left_out"] = raw["left_out"]
    return found


def write_up_next(state_dir: str | Path, up_next: UpNext) -> None:
    write_atomic(up_next_path(state_dir), json.dumps(up_next))


def read_limits(state_dir: str | Path) -> Limits:
    raw = _read(limits_path(state_dir))
    return Limits(at=raw.get("at", 0), models=[m for m in raw.get("models", []) if "limits" in m])


def write_limits(state_dir: str | Path, limits: Limits) -> None:
    write_atomic(limits_path(state_dir), json.dumps(limits))


def read_usage(control_dir: str | Path) -> Usage:
    raw = _read(usage_path(control_dir))
    return Usage(at=raw.get("at", 0), windows=raw.get("windows", {}))


def write_usage(control_dir: str | Path, usage: Usage) -> None:
    write_atomic(usage_path(control_dir), json.dumps(usage))


def read_halt(control_dir: str | Path) -> Halt:
    """The halt flag. A flag that can't be parsed halts everything."""
    try:
        return Halt(**json.loads(halt_path(control_dir).read_text()))
    except FileNotFoundError:
        return Halt()
    except (ValueError, TypeError):
        return Halt(all=True)


def write_halt(control_dir: str | Path, halt: Halt) -> None:
    write_atomic(halt_path(control_dir), json.dumps(asdict(halt)) + "\n")


def log_event(state_dir: str | Path, kind: str, key: str, **fields: object) -> None:
    path = events_path(state_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a") as f:
        f.write(json.dumps({"at": time.time(), "kind": kind, "key": key, **fields}) + "\n")


def read_events(state_dir: str | Path, since: float) -> list[dict]:
    path = events_path(state_dir)
    lines = path.read_text().splitlines() if path.exists() else []
    return [event for event in map(json.loads, lines) if event["at"] >= since]


def last_events(state_dir: str | Path) -> dict[str, dict[str, float]]:
    """{ticket: {kind of event: when it was last logged}}, from the end of the log."""
    try:
        with open(events_path(state_dir), "rb") as f:
            f.seek(max(0, f.seek(0, 2) - LOG_TAIL))
            lines = f.read().splitlines()
    except OSError:
        return {}
    last: dict[str, dict[str, float]] = {}
    for line in lines:
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and "key" in event and "at" in event:
            last.setdefault(event["key"], {})[str(event.get("kind"))] = event["at"]
    return last
