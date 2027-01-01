"""What the hosted trackers share: a small REST client, and tickets joined to their MRs."""

import http.client
import json
import os
import posixpath
import re
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from abc import ABC, abstractmethod
from collections import OrderedDict
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from email.message import Message
from functools import cache
from itertools import repeat
from typing import Any, NotRequired, Protocol, TypedDict

from factory.tracker import (
    CI,
    COMPLETE,
    READY,
    STATUS_PREFIX,
    Branch,
    Budget,
    JobProgress,
    LabelSet,
    MergeRequest,
    Scope,
    ServiceError,
    Ticket,
    named_repos,
)

TIMEOUT_SECONDS = 30
SILENT = "did not answer"
PAGE = 100
STACK_MAX = 20
RECENT = 50
KEPT_ANSWERS = 512
KEPT_BYTES = 8 * 1024 * 1024
LIMIT_WAIT = 60
NO_REVIEWERS = "Change requests from reviewers will be ignored"


class Issue(TypedDict):
    """Something that isn't set up right, how to fix it, and the services that can't be used until it is.

    `about` is the repo or project it names, and `gone` whether the service says there is none. One that is `noted`
    was checked, and only part of the work can't be done there."""

    text: str
    fix: str
    stops: list[str]
    about: NotRequired[str]
    gone: NotRequired[bool]
    noted: NotRequired[bool]
    setting: NotRequired[str]


@cache
def _opener() -> urllib.request.OpenerDirector:
    """One for the process: urlopen reads every certificate again for each request, which takes longer than the rest."""
    return urllib.request.build_opener(urllib.request.HTTPSHandler(context=ssl.create_default_context()))


class Line:
    """One connection to a service, kept open between GETs, since setting one up costs more than the request."""

    def __init__(self, url: str):
        parts = urllib.parse.urlsplit(url)
        self.kind = {"http": http.client.HTTPConnection, "https": http.client.HTTPSConnection}.get(parts.scheme)
        self.host = parts.netloc
        proxied = parts.scheme in urllib.request.getproxies() and not urllib.request.proxy_bypass(self.host)
        self.usable = bool(self.kind and self.host) and not proxied
        self.open: http.client.HTTPConnection | None = None

    def get(self, url: str, headers: dict[str, str]) -> tuple[int, Message, bytes]:
        """(status, headers, body). A kept connection that the service has closed since is opened again."""
        assert self.kind
        parts = urllib.parse.urlsplit(url)
        path = f"{parts.path}?{parts.query}" if parts.query else parts.path
        while True:
            kept = self.open is not None
            self.open = self.open or self.kind(self.host, timeout=TIMEOUT_SECONDS)
            try:
                self.open.request("GET", path, headers={"User-Agent": "software-factory", **headers})
                response = self.open.getresponse()
                body = response.read()
            except (OSError, http.client.HTTPException) as e:
                self.close()
                if kept and not isinstance(e, TimeoutError):
                    continue
                raise
            if response.will_close:
                self.close()
            return response.status, response.headers, body

    def close(self) -> None:
        if self.open:
            self.open.close()
        self.open = None


class NotFound(Exception):
    def __init__(self, path: str, service: str = "The service"):
        super().__init__(path)
        self.service = service
        self.short = f"{service} can't find it, or the token can't see it"


class Denied(ServiceError):
    """The service knows us, and this is not something we may see or do."""


class Rejected(ServiceError):
    """The service answered, and will not take what was sent."""


HUNK = re.compile(r"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def patch_lines(patch: str) -> dict[int, int | None]:
    """The lines of the new file that a diff of one file shows, each with its line in the old one, None if added."""
    found: dict[int, int | None] = {}
    old = new = old_left = new_left = 0
    for line in patch.splitlines():
        if old_left <= 0 and new_left <= 0:
            if at := HUNK.match(line):
                old, old_left = int(at[1]), int(at[2] or 1)
                new, new_left = int(at[3]), int(at[4] or 1)
        elif line.startswith("+"):
            found[new] = None
            new, new_left = new + 1, new_left - 1
        elif line.startswith("-"):
            old, old_left = old + 1, old_left - 1
        elif not line.startswith("\\"):
            found[new] = old
            old, old_left, new, new_left = old + 1, old_left - 1, new + 1, new_left - 1
    return found


def timestamp(text: str) -> float:
    return datetime.fromisoformat(text).timestamp()


class Answers:
    """The last answer to each request and its ETag, the least used dropped first so that memory stays bounded."""

    def __init__(self, count: int = KEPT_ANSWERS, size: int = KEPT_BYTES):
        self.count, self.size = count, size
        self.held = 0
        self.kept: OrderedDict[str, tuple[str, bytes]] = OrderedDict()

    def get(self, url: str) -> tuple[str, bytes] | None:
        found = self.kept.get(url)
        if found:
            self.kept.move_to_end(url)
        return found

    def keep(self, url: str, tag: str, data: bytes) -> None:
        old = self.kept.pop(url, None)
        self.held -= len(old[1]) if old else 0
        if not tag or len(data) > self.size:
            return
        self.kept[url] = (tag, data)
        self.held += len(data)
        while len(self.kept) > self.count or self.held > self.size:
            self.held -= len(self.kept.popitem(last=False)[1][1])


def _number(headers: Message, name: str) -> int | None:
    """A rate limit header, with or without the X- that some tools put first."""
    text = headers.get(f"X-RateLimit-{name}") or headers.get(f"RateLimit-{name}") or ""
    return int(text) if text.isdecimal() else None


def _budget(headers: Message, before: Budget, code: int, now: float) -> Budget:
    left, limit, reset = (_number(headers, name) for name in ("Remaining", "Limit", "Reset"))
    after = before if left is None else Budget(left, limit, reset or 0, before.wait_until)
    retry = headers.get("Retry-After") or ""
    if code == 429 or (code == 403 and (retry or left == 0)):
        until = now + int(retry) if retry.isdecimal() else max(after.reset, now + LIMIT_WAIT)
        return replace(after, wait_until=until)
    return after


class Rest:
    """JSON over HTTP. The token is read from the environment on each call, never stored.

    A GET asks only for what changed since the last one, which some tools don't count against their limit."""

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
        self.answers = Answers()
        self.budget = Budget()
        self.line = Line(self.url)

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

    def _send(self, method: str, path: str, body: dict | None, params: dict[str, Any], keep: bool = False) -> bytes:
        """The answer. The token stays with this service: a redirect to another place doesn't carry it."""
        if self.token_env not in os.environ:
            raise self._error(f"{self.name}'s token is missing", f"{self.token_env} is not set")
        query = f"?{urllib.parse.urlencode(params, doseq=True)}" if params else ""
        headers = {"Accept": "application/json", "Content-Type": "application/json", **self.also}
        data = None if body is None else json.dumps(body).encode()
        url = f"{self.url}{path}{query}"
        cached = self.answers.get(url) if keep else None
        if cached:
            headers["If-None-Match"] = cached[0]
        try:
            code, told, answer = self._fetch(method, url, headers, data)
        except (ValueError, http.client.InvalidURL) as e:
            raise self._error(f"{self.name}'s url or token can't be used", type(e).__name__) from None
        except OSError as e:
            raise self._error(f"{self.name} {SILENT}", f"{method} {path}: {e}") from e
        except http.client.HTTPException as e:
            raise self._error(f"{self.name} {SILENT}", f"{method} {path}: {type(e).__name__}") from e
        self.budget = _budget(told, self.budget, code, time.time())
        if code == 304 and cached:
            return cached[1]
        if code == 404:
            raise NotFound(path, self.name)
        if code == 403:
            raise Denied(self._refusal(code), f"{method} {path}: HTTP {code}", self.name)
        if 400 <= code < 500 and code not in (401, 429):
            raise Rejected(self._refusal(code), f"{method} {path}: HTTP {code}", self.name)
        if code >= 300:
            raise self._error(self._refusal(code), f"{method} {path}: HTTP {code}")
        if keep:
            self.answers.keep(url, told.get("ETag") or "", answer)
        return answer

    def _fetch(self, method: str, url: str, headers: dict[str, str], data: bytes | None) -> tuple[int, Message, bytes]:
        """A GET goes down the kept connection. A redirect, a proxy and every change go through urllib."""
        token = self.prefix + os.environ[self.token_env]
        if method == "GET" and self.line.usable:
            code, told, answer = self.line.get(url, {**headers, self.header: token})
            if not 300 <= code < 400 or code == 304:
                return code, told, answer
        request = urllib.request.Request(url, method=method, headers=headers, data=data)
        request.add_unredirected_header(self.header, token)
        try:
            with _opener().open(request, timeout=TIMEOUT_SECONDS) as response:
                return response.status, response.headers, response.read()
        except urllib.error.HTTPError as e:
            return e.code, e.headers, b""

    def text(self, path: str) -> str:
        """An answer that is plain text, such as a log."""
        return self._send("GET", path, None, {}).decode(errors="replace")

    def call(self, method: str, path: str, /, body: dict | None = None, **params: Any) -> Any:
        text = self._send(method, path, body, params, keep=method == "GET")
        try:
            return json.loads(text) if text else None
        except ValueError as e:
            raise self._error(f"{self.name} gave an answer that isn't JSON", f"{method} {path}") from e

    def pages(self, path: str, /, every: bool = True, **params: Any) -> list[dict]:
        """All of them, or the first page."""
        found: list[dict] = []
        page = 1
        while True:
            batch = self.call("GET", path, per_page=PAGE, page=page, **params)
            found += batch
            if len(batch) < PAGE or not every:
                return found
            page += 1


def oldest_first(comments: list[dict]) -> list[dict]:
    """A ticket's comments as they were posted, by the number the service gave each. The first claim wins, so this
    can't rest on the order a service happens to list them in."""
    return sorted(comments, key=lambda c: int(c["id"]))


def by_repo(mrs: Sequence[MergeRequest]) -> dict[str, list[MergeRequest]]:
    found: dict[str, list[MergeRequest]] = {}
    for mr in mrs:
        found.setdefault(mr.repo, []).append(mr)
    return found


TOKEN_FILE = "~/.config/software-factory/env"


def ask(api: Rest, who: str, needed: dict[str, str]) -> Iterator[Issue]:
    """Whether the service answers and knows us, then whether it shows each thing the settings name. `who` can be one
    of those: when only that one is missing, the service did answer."""
    try:
        api.call("GET", who)
    except (ServiceError, NotFound) as e:
        if isinstance(e, NotFound) and who in needed.values():
            yield from _missing(api, needed)
            return
        if api.token_env not in os.environ:
            fix = f"Put {api.token_env}=... in {TOKEN_FILE}, readable by you only (chmod 600)."
        else:
            fix = f"Check its url ({api.url}) and the token in {api.token_env}."
        yield Issue(text=e.short, fix=fix, stops=[api.name])
        return
    yield from _missing(api, needed)


def _missing(api: Rest, needed: dict[str, str]) -> Iterator[Issue]:
    for what, path in needed.items():
        try:
            api.call("GET", path)
        except (ServiceError, NotFound) as e:
            yield Issue(
                text=f"{api.name} doesn't show {what}",
                fix=f"{e.short}. Check its name, and that the token can read it.",
                stops=[api.name],
                about=what,
                gone=isinstance(e, NotFound),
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
    its own, under its own name, and is where to start on it.
    """

    paths: dict[str, str]
    apart: bool = False
    """Whether the repo that holds the tickets says nothing about where the code is."""

    @classmethod
    def from_settings(cls, settings: dict, code: dict, project: str) -> "Homes":
        if settings.get("issues"):
            return cls({settings.get("project", project): settings["issues"]}, True)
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

    def shown(self, api: Rest, who: str, base: Callable[[str], str]) -> Iterator[Issue]:
        """What `ask` finds out about the repos that hold the tickets, each said of the project it is."""
        named = {f"repo {path}": f"project {project}" for project, path in self.paths.items()}
        for issue in ask(api, who, {f"repo {path}": base(path) for path in self.paths.values()}):
            if "about" in issue:
                issue["about"] = named[issue["about"]]
            yield issue

    def key_of(self, path: str, number: int) -> str:
        """The ticket an issue is, or "" for one in a repo that holds no tickets."""
        return next((f"{project}-{number}" for project, held in self.paths.items() if held.lower() == path.lower()), "")

    def home_of(self, project: str) -> tuple[str, str]:
        """(project, repo path) for a new issue."""
        if project not in self.paths:
            project = next(iter(self.paths))
        return project, self.paths[project]

    def repos(self, project: str) -> tuple[str, ...]:
        return () if self.apart else (project,)

    def problems(self, projects: list[str]) -> Iterator[Issue]:
        for name in projects:
            if name not in self.paths:
                yield Issue(
                    text=f"No repo holds the tickets of project {name}",
                    fix=f"In [scope], projects can name: {', '.join(self.paths)}.",
                    stops=[],
                    about=f"project {name}",
                    gone=True,
                )


class Issues(Protocol):
    name: str

    @classmethod
    def connect(cls, settings: dict, code: dict) -> "Issues": ...

    def has_user(self, name: str) -> bool | None:
        """None when the tool doesn't say who has an account."""
        ...

    def whoami(self) -> str:
        """The token's own account, or "" when the tool can't say or it is a bot."""
        ...

    def my_projects(self) -> list[str]:
        """The projects of the open tickets assigned to the token's account, where that picks projects."""
        ...

    def problems(self, projects: list[str]) -> Iterator[Issue]: ...
    def ready(self, label: str = READY) -> list[Ticket]: ...
    def completed(self, label: str, user: str, every: bool) -> list[Ticket]:
        """The tickets with this label that are assigned to `user`, open or closed, the last changed first. Only one
        page of them without `every`."""
        ...

    def get(self, key: str) -> Ticket: ...
    def blockers(self, ticket: Ticket, fresh: bool = False) -> list[str]: ...

    def add_label(self, key: str, label: str) -> None: ...
    def remove_label(self, key: str, label: str) -> None: ...
    def assign(self, key: str, user: str) -> None: ...
    def comment(self, key: str, text: str) -> None: ...
    def comments(self, key: str) -> list[dict]: ...
    def create(self, project: str, title: str, body: str) -> str: ...

    def search(self, projects: list[str], words: list[str]) -> list[Ticket]:
        """Open tickets of these projects that hold any of the words, in a few requests at most."""
        ...

    def link(self, key: str, blocker: str) -> None: ...

    def updated(self, keys: Sequence[str]) -> dict[str, str]:
        """A stamp for each of these tickets that changed lately, asked in as few requests as the tool allows."""
        ...

    def budget(self) -> Budget: ...


class CodeHost(Protocol):
    name: str
    projects: dict[str, str]

    @classmethod
    def connect(cls, settings: dict, code: dict) -> "CodeHost": ...

    def has_user(self, name: str) -> bool | None:
        """None when the tool doesn't say who has an account."""
        ...

    def whoami(self) -> str: ...

    def may_open_mrs(self, repo: str) -> bool | None:
        """None when the tool doesn't say."""
        ...

    def problems(self) -> Iterator[Issue]: ...
    def mrs_from(self, repo: str, branch: str) -> list[MergeRequest]: ...
    def branches(self, repo: str, prefix: str) -> list[Branch]: ...
    def activity(self, mr: MergeRequest, since: float) -> list[dict]: ...
    def head(self, repo: str) -> str: ...
    def default_branch(self, repo: str) -> str: ...

    def conflict(self, mr: MergeRequest) -> bool | None: ...
    def ci(self, mr: MergeRequest) -> CI | None: ...
    def ci_files(self, mr: MergeRequest) -> bool | None: ...

    def progress(self, mr: MergeRequest) -> list[JobProgress]: ...

    def find(self, repo: str, number: int) -> MergeRequest: ...
    def open_mr(
        self, repo: str, branch: str, base: str, title: str, text: str, draft: bool = False
    ) -> MergeRequest: ...
    def mark(self, mr: MergeRequest, status: str, prefix: str = STATUS_PREFIX) -> None:
        """Put this status label, and no other with its prefix, on it. "" takes any off. Nothing happens where MRs
        have no labels."""
        ...

    def description(self, mr: MergeRequest) -> str: ...

    def describe(self, mr: MergeRequest, text: str) -> None: ...
    def reply(self, mr: MergeRequest, text: str, thread: str | None) -> None: ...
    def failed_logs(self, mr: MergeRequest) -> list[tuple[str, str]]: ...
    def said(self, mr: MergeRequest) -> list[tuple[str, str]]:
        """("path:line" or "", text) of every comment on the MR, whoever wrote it."""
        ...

    def diff(self, mr: MergeRequest) -> dict[str, dict[int, int | None]]:
        """The lines each changed file shows, as patch_lines gives them."""
        ...

    def note_line(self, mr: MergeRequest, text: str, path: str, line: int, old: int | None) -> None:
        """Comment on a line that diff gave."""
        ...

    def move_branch(self, repo: str, old: str, new: str) -> None: ...
    def delete_branch(self, repo: str, name: str) -> None: ...
    def updated(self, mrs: Sequence[MergeRequest]) -> dict[str, str]:
        """A stamp by name for each of these MRs that changed lately, which changes too when its CI finishes."""
        ...

    def budget(self) -> Budget: ...
    def repos_in(self, where: str) -> list[tuple[str, bool]]:
        """(path, whether it is archived) of every repo in a group, or of a repo and its submodules."""
        ...


def submodules(text: str, parent: str, host: str) -> list[tuple[str, bool]]:
    """The repos that a .gitmodules names on the same host, as repos_in gives them. Others can't be reached."""
    found = []
    for url in re.findall(r"^\s*url\s*=\s*(\S+)\s*$", text, re.MULTILINE):
        if url.startswith(("./", "../")):
            path = posixpath.normpath(posixpath.join(parent, url))
        elif at := re.fullmatch(r"(?:[a-z+]+://)?(?:[^@/]+@)?([^/:]+)(?::\d+/|[:/])/?(.+)", url):
            path = at[2] if at[1].lower() == host else ""
        else:
            path = ""
        path = path.strip("/").removeprefix("scm/").removesuffix(".git")
        if "/" in path and not path.startswith(".."):
            found.append((path, False))
    return found


class HostedTracker:
    """A tracker whose tickets live in one service and whose branches and MRs may live in another."""

    def __init__(
        self,
        issues: Issues,
        host: CodeHost,
        also: Callable[[str], list[str]] = lambda key: [],
        branch_conflict: Callable[[Branch], bool | None] = lambda branch: None,
        labels: LabelSet | None = None,
    ):
        """`also` names repos a ticket touches that the ticket itself doesn't. A code host only knows about an MR's
        conflicts, so `branch_conflict` finds those of a branch without one."""
        self.left_out: list[tuple[Ticket, str]] = []
        self.issues = issues
        self.host = host
        self.also = also
        self.labels = labels or LabelSet()
        self.assign = issues.assign
        self.create = issues.create
        self.search = issues.search
        self.link = issues.link
        self.blockers = issues.blockers
        self.move_branch = host.move_branch
        self.delete_branch = host.delete_branch
        self.head = host.head
        self.mrs_from = host.mrs_from
        self.conflict = host.conflict
        self.branch_conflict = branch_conflict
        self.ci = host.ci
        self.progress = host.progress
        self.said = host.said
        self.diff = host.diff
        self.note_line = host.note_line
        self.description = host.description
        self.describe = host.describe

    def add_label(self, key: str, label: str) -> None:
        self.issues.add_label(key, self.labels.there(label))

    def remove_label(self, key: str, label: str) -> None:
        self.issues.remove_label(key, self.labels.there(label))

    def comment(self, key: str, text: str) -> None:
        self.issues.comment(key, self.labels.say(text))

    def comments(self, key: str) -> list[dict]:
        return [{**one, "text": self.labels.heard(one["text"])} for one in self.issues.comments(key)]

    def note(self, mr: MergeRequest, text: str) -> None:
        self.host.reply(mr, text, None)

    def glance(self, watched: Mapping[str, Sequence[MergeRequest]]) -> dict[str, str]:
        tickets = self.issues.updated(list(watched))
        mrs = self.host.updated([mr for found in watched.values() for mr in found])
        return {
            key: "|".join([tickets.get(key, ""), *(mrs.get(str(mr), "") for mr in found)])
            for key, found in watched.items()
            if key in tickets or any(str(mr) in mrs for mr in found)
        }

    def budgets(self) -> list[tuple[str, Budget]]:
        return [(self.issues.name, self.issues.budget()), (self.host.name, self.host.budget())]

    def ready(self, scope: Scope) -> list[Ticket]:
        found = sorted(map(self._placed, self.issues.ready(self.labels.there(READY))), key=lambda t: t.key)
        self.left_out = [(t, why) for t in found if (why := scope.left_out(t))]
        return [t for t in found if scope.admits(t)]

    def completed(self, user: str, every: bool) -> list[Ticket]:
        return list(map(self._placed, self.issues.completed(self.labels.there(COMPLETE), user, every)))

    def _placed(self, ticket: Ticket) -> Ticket:
        """With the factory's own names for its labels, and the repos its text names, if it has a line that does."""
        ticket = replace(ticket, labels=self.labels.here(ticket.labels))
        named = named_repos(ticket.text, self.host.projects)
        return ticket if named is None else replace(ticket, repos=named)

    def _repos(self, ticket: Ticket) -> list[str]:
        """Those the settings know. A ticket can name others, and then isn't claimed."""
        return [name for name in dict.fromkeys([*ticket.repos, *self.also(ticket.key)]) if name in self.host.projects]

    def branches_of(self, repo: str) -> list[str]:
        """The repo's branches, the default one first, without the factory's own."""
        default = self.host.default_branch(repo)
        names = sorted(b.name for b in self.host.branches(repo, "") if not b.name.startswith("ai/"))
        return [default, *(name for name in names if name != default)]

    def ci_files(self, mr: MergeRequest) -> bool | None:
        return self.host.ci_files(mr)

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

    def mark(self, key: str, status: str) -> None:
        for mr in self.mrs(self._placed(self.issues.get(key))):
            if mr.state == "open":
                try:
                    self.host.mark(mr, self.labels.there(status), self.labels.there(STATUS_PREFIX))
                except NotFound as e:
                    raise ServiceError(f"{self.host.name} doesn't let this account label {mr}", str(e)) from e

    def get(self, key: str) -> Ticket:
        ticket = self._placed(self.issues.get(key))
        states = [mr.state for mr in self.mrs(ticket)] if ticket.closed else []
        return replace(ticket, merged="merged" in states and "open" not in states, open_mr="open" in states)

    def branches(self, ticket: Ticket) -> list[Branch]:
        """The ticket's pushed branches, whether or not they have an MR."""
        return [b for repo in self._repos(ticket) for b in self._pushed(repo, ticket.key)]

    def _pushed(self, repo: str, key: str) -> list[Branch]:
        mine = re.compile(rf"ai/{re.escape(key)}(-\d+)?")
        return [b for b in self.host.branches(repo, f"ai/{key}") if mine.fullmatch(b.name)]

    def has_ai_work(self, ticket: Ticket) -> bool:
        if self._repos(ticket):
            return bool(self.branches(ticket) or self.mrs(ticket))
        return any(map(self._pushed_to, self.host.projects, repeat(ticket.key)))

    def _pushed_to(self, repo: str, key: str) -> bool:
        try:
            return bool(self._pushed(repo, key))
        except NotFound:
            return False

    def changes(self, key: str, since: float) -> list[dict]:
        """New comments on the ticket and its open MRs. CI and conflicts are watched separately."""
        found = [{"kind": "comment", **c} for c in self.comments(key)]
        for mr in self.mrs(self._placed(self.issues.get(key))):
            if mr.state == "open":
                found += [{"kind": "mr_comment", "mr": str(mr), **e} for e in self.host.activity(mr, since)]
        return sorted((e for e in found if e["at"] > since), key=lambda e: e["at"])
