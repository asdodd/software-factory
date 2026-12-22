"""What the hosted trackers share: a small REST client, and tickets joined to their MRs."""

import http.client
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import replace
from datetime import datetime
from typing import Any, Protocol

from factory.tracker import CI, Branch, MergeRequest, Scope, ServiceError, Ticket

TIMEOUT_SECONDS = 30
PAGE = 100
STACK_MAX = 20


class NotFound(Exception):
    def __init__(self, path: str, service: str = "The service"):
        super().__init__(path)
        self.short = f"{service} can't find it, or the token can't see it"


def timestamp(text: str) -> float:
    return datetime.fromisoformat(text).timestamp()


class Rest:
    """JSON over HTTP. The token is read from the environment on each call, never stored."""

    def __init__(self, url: str, token_env: str, header: str = "Authorization", prefix: str = "Bearer ",
                 name: str = "The service"):
        self.url = url.rstrip("/")
        self.token_env = token_env
        self.header, self.prefix = header, prefix
        self.name = name

    def _refusal(self, code: int) -> str:
        if code == 401:
            return f"{self.name} refused the token"
        if code == 403:
            return f"{self.name} denied access"
        if code == 429:
            return f"{self.name} is limiting requests"
        return f"{self.name} {'has a problem' if code >= 500 else 'refused the request'} (HTTP {code})"

    def call(self, method: str, path: str, body: dict | None = None, **params: Any) -> Any:
        if self.token_env not in os.environ:
            raise ServiceError(f"{self.name}'s token is missing", f"{self.token_env} is not set")
        query = f"?{urllib.parse.urlencode(params)}" if params else ""
        headers = {"Accept": "application/json", "Content-Type": "application/json",
                   self.header: self.prefix + os.environ[self.token_env]}
        data = None if body is None else json.dumps(body).encode()
        try:
            request = urllib.request.Request(f"{self.url}{path}{query}", method=method, headers=headers, data=data)
            with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
                text = response.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise NotFound(path, self.name) from e
            raise ServiceError(self._refusal(e.code), f"{method} {path}: HTTP {e.code}") from e
        except OSError as e:
            raise ServiceError(f"{self.name} did not answer", f"{method} {path}: {e}") from e
        except (ValueError, http.client.HTTPException) as e:
            raise ServiceError(f"{self.name}'s url or token can't be used", type(e).__name__) from None
        try:
            return json.loads(text) if text else None
        except ValueError as e:
            raise ServiceError(f"{self.name} gave an answer that isn't JSON", f"{method} {path}") from e

    def pages(self, path: str, **params: Any) -> list[dict]:
        found: list[dict] = []
        page = 1
        while True:
            batch = self.call("GET", path, per_page=PAGE, page=page, **params)
            found += batch
            if len(batch) < PAGE:
                return found
            page += 1


class Issues(Protocol):
    def ready(self) -> list[Ticket]: ...
    def get(self, key: str) -> Ticket: ...
    def add_label(self, key: str, label: str) -> None: ...
    def remove_label(self, key: str, label: str) -> None: ...
    def assign(self, key: str, user: str) -> None: ...
    def comment(self, key: str, text: str) -> None: ...
    def comments(self, key: str) -> list[dict]: ...


class CodeHost(Protocol):
    def mrs_from(self, repo: str, branch: str) -> list[MergeRequest]: ...
    def branches(self, repo: str, prefix: str) -> list[Branch]: ...
    def activity(self, mr: MergeRequest, since: float) -> list[dict]: ...
    def conflict(self, mr: MergeRequest) -> bool | None: ...
    def ci(self, mr: MergeRequest) -> CI | None: ...


class HostedTracker:
    """A tracker whose tickets live in one service and whose branches and MRs may live in another."""

    def __init__(self, issues: Issues, host: CodeHost):
        self.issues = issues
        self.host = host
        self.add_label = issues.add_label
        self.remove_label = issues.remove_label
        self.assign = issues.assign
        self.comment = issues.comment
        self.comments = issues.comments
        self.conflict = host.conflict
        self.ci = host.ci

    def ready(self, scope: Scope) -> list[Ticket]:
        return sorted((t for t in self.issues.ready() if scope.admits(t)), key=lambda t: t.key)

    def mrs(self, ticket: Ticket) -> list[MergeRequest]:
        found = []
        for repo in ticket.repos:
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
        return [b for repo in ticket.repos for b in self.host.branches(repo, f"ai/{ticket.key}")
                if mine.fullmatch(b.name)]

    def has_ai_work(self, ticket: Ticket) -> bool:
        return bool(self.branches(ticket) or self.mrs(ticket))

    def changes(self, key: str, since: float) -> list[dict]:
        """New comments on the ticket and its open MRs. CI and conflicts are watched separately."""
        found = [{"kind": "comment", **c} for c in self.issues.comments(key)]
        for mr in self.mrs(self.issues.get(key)):
            if mr.state == "open":
                found += [{"kind": "mr_comment", "mr": str(mr), **e} for e in self.host.activity(mr, since)]
        return sorted((e for e in found if e["at"] > since), key=lambda e: e["at"])
