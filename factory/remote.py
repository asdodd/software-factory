"""What the hosted trackers share: a small REST client, and tickets joined to their MRs."""

import http.client
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Protocol, TypedDict

from factory.tracker import CI, Branch, JobProgress, MergeRequest, Scope, ServiceError, Ticket

TIMEOUT_SECONDS = 30
SILENT = "did not answer"
PAGE = 100
STACK_MAX = 20
REPO_LABEL = "repo:"


class Issue(TypedDict):
    """Something that isn't set up right, how to fix it, and the services that can't be used until it is."""

    text: str
    fix: str
    stops: list[str]


class NotFound(Exception):
    def __init__(self, path: str, service: str = "The service"):
        super().__init__(path)
        self.service = service
        self.short = f"{service} can't find it, or the token can't see it"


def timestamp(text: str) -> float:
    return datetime.fromisoformat(text).timestamp()


class Rest:
    """JSON over HTTP. The token is read from the environment on each call, never stored."""

    def __init__(
        self,
        url: str,
        token_env: str,
        header: str = "Authorization",
        prefix: str = "Bearer ",
        name: str = "The service",
        also: dict[str, str] | None = None,
    ):
        self.url = url.rstrip("/")
        self.token_env = token_env
        self.header, self.prefix = header, prefix
        self.also = also or {}
        self.name = name

    def _error(self, short: str, detail: str) -> ServiceError:
        return ServiceError(short, detail, self.name)

    def _refusal(self, code: int) -> str:
        if code == 401:
            return f"{self.name} refused the token"
        if code == 403:
            return f"{self.name} denied access"
        if code == 429:
            return f"{self.name} is limiting requests"
        return f"{self.name} {'has a problem' if code >= 500 else 'refused the request'} (HTTP {code})"

    def _send(self, method: str, path: str, body: dict | None, params: dict[str, Any]) -> bytes:
        """The answer. The token stays with this service: a redirect to another place doesn't carry it."""
        if self.token_env not in os.environ:
            raise self._error(f"{self.name}'s token is missing", f"{self.token_env} is not set")
        query = f"?{urllib.parse.urlencode(params)}" if params else ""
        headers = {"Accept": "application/json", "Content-Type": "application/json", **self.also}
        data = None if body is None else json.dumps(body).encode()
        try:
            request = urllib.request.Request(f"{self.url}{path}{query}", method=method, headers=headers, data=data)
            request.add_unredirected_header(self.header, self.prefix + os.environ[self.token_env])
            with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
                return response.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise NotFound(path, self.name) from e
            raise self._error(self._refusal(e.code), f"{method} {path}: HTTP {e.code}") from e
        except OSError as e:
            raise self._error(f"{self.name} {SILENT}", f"{method} {path}: {e}") from e
        except (ValueError, http.client.HTTPException) as e:
            raise self._error(f"{self.name}'s url or token can't be used", type(e).__name__) from None

    def text(self, path: str) -> str:
        """An answer that is plain text, such as a log."""
        return self._send("GET", path, None, {}).decode(errors="replace")

    def call(self, method: str, path: str, body: dict | None = None, **params: Any) -> Any:
        text = self._send(method, path, body, params)
        try:
            return json.loads(text) if text else None
        except ValueError as e:
            raise self._error(f"{self.name} gave an answer that isn't JSON", f"{method} {path}") from e

    def pages(self, path: str, **params: Any) -> list[dict]:
        found: list[dict] = []
        page = 1
        while True:
            batch = self.call("GET", path, per_page=PAGE, page=page, **params)
            found += batch
            if len(batch) < PAGE:
                return found
            page += 1


def ask(api: Rest, who: str, needed: dict[str, str]) -> Iterator[Issue]:
    """Whether the service answers and knows us, then whether it shows each thing the settings name."""
    try:
        api.call("GET", who)
    except (ServiceError, NotFound) as e:
        yield Issue(text=e.short, fix=f"Check its url ({api.url}) and the token in {api.token_env}.", stops=[api.name])
        return
    for what, path in needed.items():
        try:
            api.call("GET", path)
        except (ServiceError, NotFound) as e:
            yield Issue(
                text=f"{api.name} doesn't show {what}",
                fix=f"{e.short}. Check its name, and that the token can read it.",
                stops=[api.name],
            )


@dataclass(frozen=True)
class Result:
    """One of the checks on a commit: waiting, running, passed, failed or canceled."""

    name: str
    state: str
    started: float | None = None
    finished: float | None = None


def one_run(sha: str, results: list[Result]) -> CI | None:
    """All the checks on a commit as one run, for a tool that reports each by itself."""
    if not results:
        return None
    states = {r.state for r in results}
    started = min((r.started for r in results if r.started), default=time.time())
    if states & {"waiting", "running"}:
        return CI(sha, "running", started, queued=states == {"waiting"})
    finished = max((r.finished for r in results if r.finished), default=started)
    status = next(s for s in ("failed", "canceled", "passed") if s in states)
    return CI(
        f"{sha}-{finished}",
        status,
        started,
        finished,
        ", ".join(sorted(r.name for r in results if r.state == "failed")),
    )


class Branches(ABC):
    """Moving and deleting a branch, for a code host that can list, create and remove one."""

    @abstractmethod
    def branches(self, repo: str, prefix: str) -> list[Branch]: ...

    @abstractmethod
    def _create_branch(self, repo: str, name: str, source: str) -> None: ...

    @abstractmethod
    def _remove_branch(self, repo: str, name: str) -> None: ...

    def move_branch(self, repo: str, old: str, new: str) -> None:
        """Safe to repeat: a move that got halfway, or all the way, is finished or left alone."""
        have = {b.name for b in [*self.branches(repo, old), *self.branches(repo, new)]}
        if new not in have:
            self._create_branch(repo, new, old)
        if old in have:
            self.delete_branch(repo, old)

    def delete_branch(self, repo: str, name: str) -> None:
        if any(b.name == name for b in self.branches(repo, name)):
            self._remove_branch(repo, name)


@dataclass(frozen=True)
class Homes:
    """Where the tickets are, in a tool that only numbers issues per repo: PREFIX-12 is issue 12 of paths[PREFIX].

    With `issues` set, one repo holds every ticket, and `project` is its prefix. Without it, each code repo holds
    its own, under its own name. A ticket's repos are its `repo:<name>` labels, or else default_repos, or its home.
    """

    paths: dict[str, str]
    default_repos: tuple[str, ...] | None = None

    @classmethod
    def from_settings(cls, settings: dict, code: dict, project: str) -> "Homes":
        if settings.get("issues"):
            return cls({settings.get("project", project): settings["issues"]}, tuple(settings.get("default_repos", [])))
        if settings.get("kind") != code.get("kind"):
            raise KeyError("issues")
        unusable = [name for name in code["projects"] if not re.fullmatch(r"[A-Za-z][\w-]*", name)]
        if unusable:
            raise SystemExit(f"tickets can't be named after {', '.join(unusable)}: set issues and project in [tickets]")
        return cls(dict(code["projects"]))

    def find(self, key: str) -> tuple[str, str]:
        """(the repo's path, the issue's number)"""
        project, _, number = key.rpartition("-")
        if project not in self.paths or not number.isdecimal():
            raise ServiceError(f"The settings name no repo that holds {key}")
        return self.paths[project], number

    def home_of(self, project: str, repo: str) -> tuple[str, str, list[str]]:
        """(project, repo path, labels) for a new issue about this repo."""
        if project not in self.paths:
            project = next(iter(self.paths))
        labels = [] if self.repos(project, frozenset()) == (repo,) else [f"{REPO_LABEL}{repo}"]
        return project, self.paths[project], labels

    def repos(self, project: str, labels: frozenset[str]) -> tuple[str, ...]:
        named = tuple(sorted(x.removeprefix(REPO_LABEL) for x in labels if x.startswith(REPO_LABEL)))
        return named or ((project,) if self.default_repos is None else self.default_repos)

    def problems(self, projects: list[str]) -> Iterator[Issue]:
        for name in projects:
            if name not in self.paths:
                yield Issue(
                    text=f"No repo holds the tickets of project {name}",
                    fix=f"In [scope], projects can name: {', '.join(self.paths)}.",
                    stops=[],
                )


class Issues(Protocol):
    name: str

    @classmethod
    def connect(cls, settings: dict, code: dict) -> "Issues": ...
    def problems(self, projects: list[str]) -> Iterator[Issue]: ...
    def ready(self) -> list[Ticket]: ...
    def get(self, key: str) -> Ticket: ...
    def add_label(self, key: str, label: str) -> None: ...
    def remove_label(self, key: str, label: str) -> None: ...
    def assign(self, key: str, user: str) -> None: ...
    def comment(self, key: str, text: str) -> None: ...
    def comments(self, key: str) -> list[dict]: ...
    def create(self, project: str, repo: str, title: str, body: str) -> str: ...


class CodeHost(Protocol):
    name: str

    @classmethod
    def connect(cls, settings: dict, code: dict) -> "CodeHost": ...

    def problems(self) -> Iterator[Issue]: ...
    def mrs_from(self, repo: str, branch: str) -> list[MergeRequest]: ...
    def branches(self, repo: str, prefix: str) -> list[Branch]: ...
    def activity(self, mr: MergeRequest, since: float) -> list[dict]: ...
    def head(self, repo: str) -> str: ...
    def conflict(self, mr: MergeRequest) -> bool | None: ...
    def ci(self, mr: MergeRequest) -> CI | None: ...
    def progress(self, mr: MergeRequest) -> list[JobProgress]: ...

    def find(self, repo: str, number: int) -> MergeRequest: ...
    def open_mr(
        self, repo: str, branch: str, base: str, title: str, text: str, draft: bool = False
    ) -> MergeRequest: ...
    def describe(self, mr: MergeRequest, text: str) -> None: ...
    def reply(self, mr: MergeRequest, text: str, thread: str | None) -> None: ...
    def failed_logs(self, mr: MergeRequest) -> list[tuple[str, str]]: ...
    def move_branch(self, repo: str, old: str, new: str) -> None: ...
    def delete_branch(self, repo: str, name: str) -> None: ...


class HostedTracker:
    """A tracker whose tickets live in one service and whose branches and MRs may live in another."""

    def __init__(
        self,
        issues: Issues,
        host: CodeHost,
        also: Callable[[str], list[str]] = lambda key: [],
        branch_conflict: Callable[[Branch], bool | None] = lambda branch: None,
    ):
        """`also` names repos a ticket touches that the ticket itself doesn't. A code host only knows about an MR's
        conflicts, so `branch_conflict` finds those of a branch without one."""
        self.issues = issues
        self.host = host
        self.also = also
        self.add_label = issues.add_label
        self.remove_label = issues.remove_label
        self.assign = issues.assign
        self.comment = issues.comment
        self.comments = issues.comments
        self.create = issues.create
        self.move_branch = host.move_branch
        self.delete_branch = host.delete_branch
        self.head = host.head
        self.mrs_from = host.mrs_from
        self.conflict = host.conflict
        self.branch_conflict = branch_conflict
        self.ci = host.ci
        self.progress = host.progress

    def ready(self, scope: Scope) -> list[Ticket]:
        return sorted((t for t in self.issues.ready() if scope.admits(t)), key=lambda t: t.key)

    def _repos(self, ticket: Ticket) -> list[str]:
        return list(dict.fromkeys([*ticket.repos, *self.also(ticket.key)]))

    def mrs(self, ticket: Ticket) -> list[MergeRequest]:
        found = []
        for repo in self._repos(ticket):
            found += self.host.mrs_from(repo, f"ai/{ticket.key}")
            for n in range(1, STACK_MAX):
                part = self.host.mrs_from(repo, f"ai/{ticket.key}-{n}")
                if not part:
                    break
                found += part
        return found

    def get(self, key: str) -> Ticket:
        ticket = self.issues.get(key)
        states = [mr.state for mr in self.mrs(ticket)] if ticket.closed else []
        return replace(ticket, merged="merged" in states and "open" not in states, open_mr="open" in states)

    def branches(self, ticket: Ticket) -> list[Branch]:
        """The ticket's pushed branches, whether or not they have an MR."""
        mine = re.compile(rf"ai/{re.escape(ticket.key)}(-\d+)?")
        return [
            b
            for repo in self._repos(ticket)
            for b in self.host.branches(repo, f"ai/{ticket.key}")
            if mine.fullmatch(b.name)
        ]

    def has_ai_work(self, ticket: Ticket) -> bool:
        return bool(self.branches(ticket) or self.mrs(ticket))

    def changes(self, key: str, since: float) -> list[dict]:
        """New comments on the ticket and its open MRs. CI and conflicts are watched separately."""
        found = [{"kind": "comment", **c} for c in self.issues.comments(key)]
        for mr in self.mrs(self.issues.get(key)):
            if mr.state == "open":
                found += [{"kind": "mr_comment", "mr": str(mr), **e} for e in self.host.activity(mr, since)]
        return sorted((e for e in found if e["at"] > since), key=lambda e: e["at"])
