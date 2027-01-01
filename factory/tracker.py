"""What the supervisor needs from a tracker, and the one that is a JSON file, for the simulator."""

import fcntl
import itertools
import json
import re
import time
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

READY = "ai-ready"
CLAIMED = "ai-claimed"
COMPLETE = "ai-complete"
STATUS_PREFIX = "ai-task::"
REAL = "ai"
REAL_ONE = "the real factory's"
"""Stands for the real factory's labels on a ticket that a test factory reads."""
PRIORITIES = ("Highest", "High", "Medium", "Low", "Lowest")
UNRANKED = 1000
UNASSIGNED = "mine+unassigned"
MODES = ("mine", UNASSIGNED, "any")
KEY = re.compile(r"[A-Za-z][\w-]*-[\w-]+")
WAITS_FOR = re.compile(r"^\W*waits for\W*:(.*)$", re.IGNORECASE | re.MULTILINE)
REPO_LINE = re.compile(r"\W*repos?\W*:(.*)", re.IGNORECASE)
BULLET = re.compile(r"\s*[-*+]\s+\S")
DRAWING = re.compile(r"^(`{3,})mermaid\n.*?^\1`*$", re.MULTILINE | re.DOTALL)
ANY_REPO = "any"
NAMED = re.compile(r"(?<![\w-])([A-Za-z][\w-]*-\d+)|#(\d+)")


def other_statuses(labels: Iterable[str], label: str, prefix: str = STATUS_PREFIX) -> list[str]:
    """The status labels to take off when `label` is added: an MR has one at a time."""
    return sorted(x for x in labels if x.startswith(prefix) and x != label)


@dataclass(frozen=True)
class LabelSet:
    """The labels a factory goes by in the ticket tool. A test factory has a set of its own, such as ai-test-ready, so
    that it and the real one never take each other's tickets. The code only knows the real names."""

    name: str = REAL

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not re.fullmatch(rf"{REAL}(-[a-z0-9]+)*", self.name):
            raise SystemExit(f'[tickets] labels should be "{REAL}", or start with "{REAL}-", such as "{REAL}-test"')

    @property
    def real(self) -> bool:
        return self.name == REAL

    def there(self, label: str) -> str:
        """The tool's name for one of the factory's labels."""
        return self.name + label.removeprefix(REAL) if label.startswith(f"{REAL}-") else label

    def here(self, labels: Iterable[str]) -> frozenset[str]:
        if self.real:
            return frozenset(labels)
        labels = frozenset(labels)
        own = {REAL + label.removeprefix(self.name) for label in labels if label.startswith(f"{self.name}-")}
        taken = {REAL_ONE} if labels & {READY, CLAIMED} else set()
        return frozenset(own | taken | {label for label in labels if not label.startswith(f"{REAL}-")})

    def say(self, text: str) -> str:
        """A comment as it is posted, naming the labels a person sees."""
        return text if self.real else re.sub(rf"\b(?:{READY}|{CLAIMED})\b", lambda found: self.there(found[0]), text)

    def heard(self, text: str) -> str:
        names = {self.there(label): label for label in (READY, CLAIMED)}
        return text if self.real else re.sub(rf"\b(?:{'|'.join(names)})\b", lambda found: names[found[0]], text)


def _repo_entries(text: str) -> Iterator[str]:
    """What the `Repo:` lines list, after the colon or as bullets below it."""
    lines = DRAWING.sub("", text).splitlines()
    for at, line in enumerate(lines):
        if not (found := REPO_LINE.match(line)):
            continue
        if re.search(r"\w", found[1]):
            yield from re.split(r"[,;]|\band\b|\s&\s", found[1])
            continue
        below = itertools.dropwhile(lambda one: not one.strip(), lines[at + 1 :])
        yield from itertools.takewhile(BULLET.match, below)


def _repo_path(word: str) -> str:
    """The path in a link to a repo, or to a page of it. Any other word stays as it is."""
    if at := re.match(r"(?:\w+://[^/]+/|[\w.-]+@[^:/]+:)(.+)", word):
        path = re.sub(r"^(?:scm/|projects/([^/]+)/repos/)", lambda found: f"{found[1]}/" if found[1] else "", at[1])
        word = re.split(r"/(?:-|tree|blob|src|pull|issues|browse|pull-requests)(?:/|$)", path)[0]
    return word.strip("./:-").removesuffix(".git")


BRANCH_LINE = re.compile(r"^[ \t>*_-]*(?:target )?branch(?:es)?[*_]*[ \t]*:[*_]*(.*)$", re.IGNORECASE | re.MULTILINE)


def named_branches(text: str) -> tuple[str, ...]:
    """The words a `Branches:` or `Branch:` line names, such as `Branches: main, release/2.x`. services.picked
    decides which of them are a repo's branches, so prose after such a line does no harm."""
    found = []
    for entry in BRANCH_LINE.findall(DRAWING.sub("", text)):
        words = (word.strip("`'\"*_.()") for word in re.split(r"[\s,;&]+", entry))
        found += [word for word in words if word and word.lower() != "and"]
    return tuple(dict.fromkeys(found))


def named_repos(text: str, paths: Mapping[str, str]) -> tuple[str, ...] | None:
    """The repos a `Repo:` line names, by name, path or link. `paths` gives each known repo's path. Beside a known one,
    other words are taken for prose. Where none is known, the first word is kept as it is, so it can be told that there
    is no such repo. None without such a line, and () for `Repo: any`."""
    known = {name.lower(): name for name in paths} | {path.lower(): name for name, path in paths.items()}
    found: list[str] = []
    for entry in _repo_entries(text):
        words = [word for raw in re.findall(r"[~\w][\w./:@~-]*", entry) if (word := _repo_path(raw))]
        found += [known[word.lower()] for word in words if word.lower() in known] or words[:1]
    if not found:
        return None
    return tuple(dict.fromkeys(name for name in found if name.lower() != ANY_REPO))


class TicketGone(Exception):
    """The ticket was deleted, or moved where this account can't see it."""


class ServiceError(RuntimeError):
    """A tracker refused, or didn't answer. `short` says so in a few words, for a person."""

    def __init__(self, short: str, detail: str = "", service: str = ""):
        super().__init__(f"{short}: {detail}" if detail else short)
        self.short = short
        self.service = service


@dataclass(frozen=True)
class MergeRequest:
    repo: str
    number: int
    state: str
    sha: str
    conflict: bool | None = None
    url: str = ""
    branch: str = ""
    base: str = ""
    merge_sha: str = ""

    def __str__(self) -> str:
        return f"{self.repo} MR {self.number}"


def mr_repo(name: str) -> str:
    """The repo in a `str(MergeRequest)` name. Any other name comes back whole."""
    return name.rsplit(" MR ", 1)[0]


@dataclass(frozen=True)
class Branch:
    repo: str
    name: str
    url: str = ""
    conflict: bool | None = None

    def __str__(self) -> str:
        return f"{self.repo} {self.name}"


@dataclass(frozen=True)
class CI:
    """One CI run on an MR's newest commit. Status is running, passed, failed or canceled.

    A run that is queued counts as running, with nothing of it started yet.
    """

    id: str
    status: str
    started: float
    finished: float | None = None
    detail: str = ""
    queued: bool = False


@dataclass(frozen=True)
class JobProgress:
    """A CI job in progress. With a step, `at` of `of` counts the job's steps; without, the run's jobs.

    Both are 0 where the tool has not said yet.
    """

    job: str
    at: int
    of: int
    step: str = ""


@dataclass(frozen=True)
class Ticket:
    key: str
    repos: tuple[str, ...]
    """Those its text names, or the one it lives in: where to start. Its agent finds the others, or all of them."""
    labels: frozenset[str]
    closed: bool
    merged: bool
    assignee: str | None = None
    open_mr: bool = False
    text: str = ""
    url: str = ""
    title: str = ""
    status: str = ""
    priority: str = ""
    rank: int = UNRANKED
    created: float = 0
    blockers: tuple[str, ...] = ()
    """The open tickets the tracker's own links say block it, where the ticket's own answer holds them."""
    link_mark: str = ""
    """For a tracker that has to be asked for those links: changes when they may have, and is empty without any."""

    @property
    def project(self) -> str:
        return self.key.rsplit("-", 1)[0]

    @property
    def waits_for(self) -> list[str]:
        """The tickets a line in its text names, as `Waits for: PROJ-12, #34`. A bare number is in its own project."""
        named = [
            key or f"{self.project}-{number}"
            for line in WAITS_FOR.findall(DRAWING.sub("", self.text))
            for key, number in NAMED.findall(line)
        ]
        return [key for key in dict.fromkeys(named) if key != self.key]


LOW_SHARE = 0.2


@dataclass(frozen=True)
class Budget:
    """What a tool last said about its request limit."""

    left: int | None = None
    limit: int | None = None
    reset: float = 0
    wait_until: float = 0

    def low(self, now: float) -> bool:
        """Little of the limit is left, and it has not been renewed since."""
        if self.left is None or not self.limit or (self.reset and now >= self.reset):
            return False
        return self.left < self.limit * LOW_SHARE


def shown(ticket: Ticket) -> dict:
    """What the board shows of a ticket, as its Watch keeps it."""
    return {
        "url": ticket.url,
        "title": ticket.title,
        "status": ticket.status,
        "priority": ticket.priority,
        "rank": ticket.rank,
    }


@dataclass(frozen=True)
class Scope:
    mode: str
    user: str
    projects: frozenset[str]
    repos: frozenset[str]
    people: frozenset[str] = frozenset()
    ignore: frozenset[str] = frozenset()
    reviewers: frozenset[str] = frozenset()

    @classmethod
    def from_config(cls, cfg: dict | None) -> "Scope":
        cfg = cfg or {}
        return cls(
            cfg.get("mode", UNASSIGNED),
            cfg.get("user", ""),
            frozenset(cfg.get("projects", [])),
            frozenset(cfg.get("repos", [])),
            frozenset(cfg.get("people", [])),
            frozenset(cfg.get("ignore", [])),
            frozenset(cfg.get("reviewers", [])),
        )

    @property
    def trusted(self) -> frozenset[str]:
        """The accounts whose comments can approve or instruct."""
        return self.people | {self.user}

    def approved_reviewer(self, account: str) -> bool:
        """Whether this account may ask for changes, given that the code tool lets it push. No list allows all."""
        return not self.reviewers or account.casefold() in {one.casefold() for one in self.reviewers}

    def problem(self) -> str | None:
        if self.mode not in MODES:
            return f"scope mode must be one of {', '.join(MODES)}"
        if not self.user or not self.projects or not self.repos:
            return "scope needs user, projects and repos; starting nothing"
        return None

    def admits(self, ticket: Ticket) -> bool:
        if ticket.project not in self.projects or REAL_ONE in ticket.labels:
            return False
        if not set(ticket.repos) <= self.repos:
            return False
        if self.mode == "mine":
            return ticket.assignee == self.user
        if self.mode == UNASSIGNED:
            return ticket.assignee in (self.user, None)
        return True

    def left_out(self, ticket: Ticket) -> str:
        """Why a ready ticket isn't listed when its person could fix that, or else "". Other people's say nothing."""
        if ticket.project not in self.projects or self.admits(ticket):
            return ""
        if self.mode in ("mine", UNASSIGNED) and ticket.assignee not in (self.user, None):
            return ""
        if REAL_ONE in ticket.labels:
            return f"The real factory's {READY} or {CLAIMED} is on it too, so this test factory leaves it alone."
        if outside := sorted(set(ticket.repos) - self.repos):
            return f"{', '.join(outside)} is not one of the repos in [scope]."
        return "It is assigned to nobody."


class Tracker(Protocol):
    left_out: list[tuple[Ticket, str]]
    """Ready tickets the last `ready` didn't give, and why, when their person can fix it."""

    def ready(self, scope: Scope) -> list[Ticket]: ...
    def completed(self, user: str, every: bool) -> list[Ticket]:
        """This person's tickets with the label ai-complete, open or closed: all, or those that changed last."""
        ...

    def get(self, key: str) -> Ticket: ...
    def blockers(self, ticket: Ticket, fresh: bool = False) -> list[str]:
        """The open tickets that the tracker's own "is blocked by" links name. `fresh` takes no kept answer that
        may be out of date."""
        ...

    def mark(self, key: str, status: str) -> None:
        """Put this status label, and no other, on the ticket's open MRs. "" takes any off."""
        ...

    def add_label(self, key: str, label: str) -> None: ...
    def remove_label(self, key: str, label: str) -> None: ...
    def assign(self, key: str, user: str) -> None: ...
    def comment(self, key: str, text: str) -> None: ...
    def comments(self, key: str) -> list[dict]: ...
    def has_ai_work(self, ticket: Ticket) -> bool: ...
    def changes(self, key: str, since: float) -> list[dict]: ...
    def mrs(self, ticket: Ticket) -> list[MergeRequest]: ...
    def mrs_from(self, repo: str, branch: str) -> list[MergeRequest]: ...
    def branches_of(self, repo: str) -> list[str]: ...

    def branches(self, ticket: Ticket) -> list[Branch]: ...
    def head(self, repo: str) -> str: ...
    def conflict(self, mr: MergeRequest) -> bool | None: ...
    def branch_conflict(self, branch: Branch) -> bool | None: ...
    def ci(self, mr: MergeRequest) -> CI | None: ...
    def ci_files(self, mr: MergeRequest) -> bool | None:
        """Whether the MR's target branch or the MR holds a CI file. None when that can't be told."""
        ...

    def create(self, project: str, title: str, body: str) -> str: ...

    def search(self, projects: list[str], words: list[str]) -> list[Ticket]:
        """Open tickets of these projects that hold any of the words, whoever made them."""
        ...

    def link(self, key: str, blocker: str) -> None:
        """Make the tracker's own "is blocked by" link. Raises ServiceError where it has none."""
        ...

    def move_branch(self, repo: str, old: str, new: str) -> None: ...
    def delete_branch(self, repo: str, name: str) -> None: ...
    def progress(self, mr: MergeRequest) -> list[JobProgress]: ...
    def glance(self, watched: Mapping[str, Sequence[MergeRequest]]) -> dict[str, str]:
        """A stamp per ticket that changes when it, its MRs or their CI do. A ticket left out waits for its full
        look."""
        ...

    def budgets(self) -> list[tuple[str, Budget]]: ...
    def said(self, mr: MergeRequest) -> list[tuple[str, str]]: ...
    def diff(self, mr: MergeRequest) -> dict[str, dict[int, int | None]]: ...
    def note(self, mr: MergeRequest, text: str) -> None: ...
    def description(self, mr: MergeRequest) -> str: ...
    def describe(self, mr: MergeRequest, text: str) -> None: ...

    def note_line(self, mr: MergeRequest, text: str, path: str, line: int, old: int | None) -> None: ...


@contextmanager
def one_writer(path: Path) -> Iterator[None]:
    """Lets one at a time read and write a file of tickets, so that no change is lost."""
    with open(f"{path}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


class FileTracker:
    """Tickets in one JSON file, written as `user`.

    {"tickets": {KEY: {repos (or one repo), labels, assignee, title, status, priority, text, closed, merged, open_mr,
    ai_branch, url, comments: [{at, author, text}],
    events: [{at, kind, author, text}], branches: [{repo, name, url, conflict}],
    mrs: [{repo, number, sha, state, conflict, url, branch,
    ci: {id, status, started, finished, detail, queued}, progress: [{job, at, of, step}]}]}}}
    heads: {repo: the newest commit on its main branch} sits next to tickets, and so does
    repo_branches: {repo: its branches, the default one first} and
    groups: {a group's path: [[a repo's path, whether it is archived]]}.
    down (one of plays) on the file, or unreachable on one ticket, plays a tracker that doesn't answer.
    """

    name = "the practice board"
    plays = ("Jira", "GitLab")

    def __init__(self, path: str | Path, user: str = ""):
        self.path = Path(path)
        self.user = user
        self.left_out: list[tuple[Ticket, str]] = []

    def _load(self) -> dict:
        data = json.loads(self.path.read_text())
        if data.get("down"):
            raise ServiceError(f"{data['down']} did not answer", service=data["down"])
        return data

    def projects(self) -> set[str]:
        return {key.rpartition("-")[0] for key in self._load()["tickets"]}

    def has_user(self, name: str) -> bool:
        tickets = self._load()["tickets"].values()
        said = (one["author"] for raw in tickets for one in raw.get("comments", []))
        return name == self.user or name in {*said, *(raw.get("assignee") for raw in tickets)}

    def repos_in(self, where: str) -> list[tuple[str, bool]]:
        groups = self._load().get("groups", {})
        if where not in groups:
            raise ServiceError(f"There is no {where}")
        return [(path, archived) for path, archived in groups[where]]

    def _raw(self, data: dict, key: str) -> dict:
        if key not in data["tickets"]:
            raise TicketGone(key)
        if data["tickets"][key].get("unreachable"):
            raise ServiceError(f"{self.plays[0]} did not answer about this ticket", service=self.plays[0])
        return data["tickets"][key]

    @contextmanager
    def _changed(self) -> Iterator[dict]:
        with one_writer(self.path):
            data = self._load()
            yield data
            new = self.path.with_name(f"{self.path.name}.new")
            new.write_text(json.dumps(data, indent=2) + "\n")
            new.replace(self.path)

    def create(self, project: str, title: str, body: str) -> str:
        with self._changed() as data:
            number = 1 + max(
                (int(k.rsplit("-", 1)[1]) for k in data["tickets"] if k.startswith(f"{project}-")), default=0
            )
            key = f"{project}-{number}"
            data["tickets"][key] = {"title": title, "text": f"{title}\n{body}", "labels": [], "comments": []}
        return key

    def search(self, projects: list[str], words: list[str]) -> list[Ticket]:
        tickets = [
            self._ticket(k, v) for k, v in sorted(self._load()["tickets"].items()) if k.rpartition("-")[0] in projects
        ]
        return [t for t in tickets if not t.closed and any(w in f"{t.title} {t.text}".lower() for w in words)]

    def link(self, key: str, blocker: str) -> None:
        with self._changed() as data:
            self._raw(data, key).setdefault("blocked_by", []).append(blocker)

    def move_branch(self, repo: str, old: str, new: str) -> None:
        with self._changed() as data:
            data.setdefault("moved", []).append([repo, old, new])

    def delete_branch(self, repo: str, name: str) -> None:
        with self._changed() as data:
            data.setdefault("deleted", []).append([repo, name])

    def _ticket(self, key: str, raw: dict) -> Ticket:
        return Ticket(
            key=key,
            repos=tuple(
                raw.get("repos") or ([raw["repo"]] if raw.get("repo") else named_repos(raw.get("text", ""), {}) or ())
            ),
            labels=frozenset(raw.get("labels", [])),
            closed=bool(raw.get("closed", False)),
            merged=bool(raw.get("merged", False)),
            assignee=raw.get("assignee"),
            open_mr=bool(raw.get("open_mr", False)),
            text=raw.get("text", ""),
            url=raw.get("url", ""),
            title=raw.get("title", ""),
            status=raw.get("status", ""),
            priority=raw.get("priority", ""),
            rank=PRIORITIES.index(raw["priority"]) if raw.get("priority") in PRIORITIES else UNRANKED,
            created=raw.get("created", 0),
            blockers=tuple(raw.get("blocked_by", [])),
        )

    def ready(self, scope: Scope) -> list[Ticket]:
        tickets = [self._ticket(k, v) for k, v in sorted(self._load()["tickets"].items())]
        found = [t for t in tickets if READY in t.labels and not t.closed]
        self.left_out = [(t, why) for t in found if (why := scope.left_out(t))]
        return [t for t in found if scope.admits(t)]

    def completed(self, user: str, every: bool) -> list[Ticket]:
        tickets = [self._ticket(k, v) for k, v in sorted(self._load()["tickets"].items())]
        return [t for t in tickets if COMPLETE in t.labels and t.assignee == user]

    def get(self, key: str) -> Ticket:
        return self._ticket(key, self._raw(self._load(), key))

    def blockers(self, ticket: Ticket, fresh: bool = False) -> list[str]:
        tickets = self._load()["tickets"]
        return [key for key in ticket.blockers if not tickets.get(key, {}).get("closed")]

    def add_label(self, key: str, label: str) -> None:
        with self._changed() as data:
            labels = self._raw(data, key).setdefault("labels", [])
            if label not in labels:
                labels.append(label)

    def mark(self, key: str, status: str) -> None:
        with self._changed() as data:
            for mr in self._raw(data, key).get("mrs", []):
                if mr.get("state", "open") == "open":
                    mr["labels"] = [status] if status else []

    def remove_label(self, key: str, label: str) -> None:
        with self._changed() as data:
            labels = self._raw(data, key).setdefault("labels", [])
            labels[:] = [x for x in labels if x != label]

    def assign(self, key: str, user: str) -> None:
        with self._changed() as data:
            self._raw(data, key)["assignee"] = user

    def comment(self, key: str, text: str) -> None:
        with self._changed() as data:
            entry = {"at": time.time(), "author": self.user, "text": text}
            self._raw(data, key).setdefault("comments", []).append(entry)

    def comments(self, key: str) -> list[dict]:
        return list(self._raw(self._load(), key).get("comments", []))

    def has_ai_work(self, ticket: Ticket) -> bool:
        raw = self._raw(self._load(), ticket.key)
        return bool(raw.get("ai_branch") or raw.get("branches"))

    def changes(self, key: str, since: float) -> list[dict]:
        raw = self._raw(self._load(), key)
        found = [{"kind": "comment", **c} for c in raw.get("comments", [])] + list(raw.get("events", []))
        return sorted((e for e in found if e["at"] > since), key=lambda e: e["at"])

    def mrs_from(self, repo: str, branch: str) -> list[MergeRequest]:
        return [
            MergeRequest(
                repo,
                m["number"],
                m.get("state", "open"),
                m["sha"],
                url=m.get("url", ""),
                branch=branch,
                base=m.get("base", ""),
                merge_sha=m.get("merge_sha", ""),
            )
            for key, raw in self._load()["tickets"].items()
            for m in raw.get("mrs", [])
            if m["repo"] == repo and m.get("branch", f"ai/{key}") == branch
        ]

    def mrs(self, ticket: Ticket) -> list[MergeRequest]:
        return [
            MergeRequest(
                m["repo"],
                m["number"],
                m.get("state", "open"),
                m["sha"],
                m.get("conflict", False),
                m.get("url", ""),
                m.get("branch", f"ai/{ticket.key}"),
            )
            for m in self._raw(self._load(), ticket.key).get("mrs", [])
        ]

    def branches(self, ticket: Ticket) -> list[Branch]:
        return [
            Branch(b["repo"], b["name"], b.get("url", ""), b.get("conflict", False))
            for b in self._raw(self._load(), ticket.key).get("branches", [])
        ]

    def branches_of(self, repo: str) -> list[str]:
        return list(self._load().get("repo_branches", {}).get(repo, ["main"]))

    def head(self, repo: str) -> str:
        return self._load().get("heads", {}).get(repo, "")

    def conflict(self, mr: MergeRequest) -> bool | None:
        return mr.conflict

    def branch_conflict(self, branch: Branch) -> bool | None:
        return branch.conflict

    def ci(self, mr: MergeRequest) -> CI | None:
        for raw in self._load()["tickets"].values():
            for m in raw.get("mrs", []):
                if (m["repo"], m["number"]) == (mr.repo, mr.number) and m.get("ci"):
                    return CI(**m["ci"])
        return None

    def ci_files(self, mr: MergeRequest) -> bool | None:
        """`no_ci` on the file lists repos without a CI file."""
        return False if mr.repo in self._load().get("no_ci", []) else None

    def _mr(self, data: dict, mr: MergeRequest) -> dict:
        return next(
            m
            for raw in data["tickets"].values()
            for m in raw.get("mrs", [])
            if (m["repo"], m["number"]) == (mr.repo, mr.number)
        )

    def said(self, mr: MergeRequest) -> list[tuple[str, str]]:
        return [(c.get("where", ""), c["text"]) for c in self._mr(self._load(), mr).get("comments", [])]

    def diff(self, mr: MergeRequest) -> dict[str, dict[int, int | None]]:
        """`diff` on an MR names the added lines of each changed file."""
        files = self._mr(self._load(), mr).get("diff", {})
        return {path: dict.fromkeys(lines) for path, lines in files.items()}

    def note_line(self, mr: MergeRequest, text: str, path: str, line: int, old: int | None) -> None:
        self._note(mr, text, f"{path}:{line}")

    def note(self, mr: MergeRequest, text: str) -> None:
        self._note(mr, text, "")

    def description(self, mr: MergeRequest) -> str:
        return self._mr(self._load(), mr).get("description", "")

    def describe(self, mr: MergeRequest, text: str) -> None:
        with self._changed() as data:
            self._mr(data, mr)["description"] = text

    def _note(self, mr: MergeRequest, text: str, where: str) -> None:
        with self._changed() as data:
            entry = {"at": time.time(), "author": self.user, "text": text, "where": where}
            self._mr(data, mr).setdefault("comments", []).append(entry)

    def glance(self, watched: Mapping[str, Sequence[MergeRequest]]) -> dict[str, str]:
        tickets = self._load()["tickets"]
        return {key: json.dumps(tickets[key], sort_keys=True) for key in watched if key in tickets}

    def budgets(self) -> list[tuple[str, Budget]]:
        """`limited` on the file plays a tool that is near its request limit."""
        limited = json.loads(self.path.read_text()).get("limited")
        return [(self.plays[0], Budget(left=1, limit=100))] if limited else []

    def progress(self, mr: MergeRequest) -> list[JobProgress]:
        return [
            JobProgress(**job)
            for raw in self._load()["tickets"].values()
            for m in raw.get("mrs", [])
            if (m["repo"], m["number"]) == (mr.repo, mr.number)
            for job in m.get("progress", [])
        ]
