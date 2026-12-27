"""Jira tickets (Data Center, REST v2)."""

import re
import urllib.parse
from collections.abc import Iterator, Sequence
from functools import cached_property

from factory.remote import PAGE, Issue, NotFound, Rest, ask, timestamp
from factory.tracker import READY, STATUS_PREFIX, UNRANKED, Budget, ServiceError, Ticket, TicketGone, other_statuses


def _blockers(links: list[dict]) -> Iterator[str]:
    """The issues an "is blocked by" link names that are not done."""
    for link in links:
        other = link.get("inwardIssue")
        if not other or link["type"]["inward"].lower() != "is blocked by":
            continue
        status = other.get("fields", {}).get("status") or {}
        if status.get("statusCategory", {}).get("key") != "done":
            yield other["key"]


class JiraIssues:
    name = "Jira"

    @classmethod
    def connect(cls, settings: dict, code: dict) -> "JiraIssues":
        api = Rest(settings["url"], settings.get("token_env", "JIRA_TOKEN"), name=cls.name)
        return cls(api, settings["repo_field"], code.get("projects", {}), settings.get("text_fields", []))

    def has_user(self, name: str) -> bool:
        try:
            self.api.call("GET", "/rest/api/2/user", username=name)
        except NotFound:
            return False
        return True

    def problems(self, projects: list[str]) -> Iterator[Issue]:
        yield from ask(
            self.api,
            "/rest/api/2/myself",
            {f"project {p}": f"/rest/api/2/project/{urllib.parse.quote(p, safe='')}" for p in projects},
        )

    def __init__(self, api: Rest, repo_field: str, projects: dict[str, str], text_fields: list[str]):
        self.api = api
        self.text_fields = ["summary", "description", *text_fields]
        self.repo_field = repo_field
        self.names = {path: name for name, path in projects.items()}
        self.fields = ",".join(
            ["labels", "assignee", "status", "priority", "created", "issuelinks", repo_field, *self.text_fields]
        )

    @cached_property
    def _ranks(self) -> dict[str, int]:
        """Each priority's place in Jira's own order, most urgent first. Empty where Jira doesn't show it."""
        try:
            return {p["name"]: i for i, p in enumerate(self.api.call("GET", "/rest/api/2/priority"))}
        except NotFound:
            return {}

    def _repos(self, value: object) -> tuple[str, ...]:
        if isinstance(value, dict):
            value = value.get("value", "")
        if isinstance(value, list):
            return tuple(dict.fromkeys(name for item in value for name in self._repos(item)))
        names = [x for x in re.split(r"[,\s]+", str(value or "")) if x]
        return tuple(dict.fromkeys(self.names.get(x, x) for x in names))

    def _ticket(self, raw: dict) -> Ticket:
        f = raw["fields"]
        priority = (f.get("priority") or {}).get("name", "")
        return Ticket(
            key=raw["key"],
            repos=self._repos(f.get(self.repo_field)),
            labels=frozenset(f["labels"]),
            closed=f["status"]["statusCategory"]["key"] == "done",
            merged=False,
            assignee=f["assignee"]["name"] if f.get("assignee") else None,
            text="\n".join(str(f.get(name) or "") for name in self.text_fields),
            url=f"{self.api.url}/browse/{raw['key']}",
            title=f.get("summary") or "",
            status=f["status"].get("name", ""),
            priority=priority,
            rank=self._ranks.get(priority, UNRANKED) if priority else UNRANKED,
            created=timestamp(f["created"]) if f.get("created") else 0,
            blockers=tuple(_blockers(f.get("issuelinks") or [])),
        )

    def ready(self) -> list[Ticket]:
        jql = f'labels = "{READY}" AND statusCategory != Done ORDER BY key'
        found: list[dict] = []
        while True:
            page = self.api.call(
                "GET", "/rest/api/2/search", jql=jql, fields=self.fields, startAt=len(found), maxResults=PAGE
            )
            found += page["issues"]
            if not page["issues"] or len(found) >= page["total"]:
                return [self._ticket(raw) for raw in found]

    def _call(self, method: str, key: str, suffix: str = "", body: dict | None = None, **params: str) -> dict:
        try:
            return self.api.call(method, f"/rest/api/2/issue/{urllib.parse.quote(key)}{suffix}", body, **params)
        except NotFound as e:
            raise TicketGone(key) from e

    def get(self, key: str) -> Ticket:
        return self._ticket(self._call("GET", key, fields=self.fields))

    def blockers(self, ticket: Ticket, fresh: bool = False) -> list[str]:
        return list(ticket.blockers)

    def budget(self) -> Budget:
        return self.api.budget

    def updated(self, keys: Sequence[str]) -> dict[str, str]:
        if not keys:
            return {}
        jql = f"key in ({','.join(sorted(keys))})"
        page = self.api.call(
            "GET", "/rest/api/2/search", jql=jql, fields="updated", maxResults=PAGE, validateQuery="false"
        )
        return {raw["key"]: raw["fields"]["updated"] for raw in page["issues"]}

    def create(self, project: str, repo: str, title: str, body: str) -> str:
        paths = {name: path for path, name in self.names.items()}
        fields = {
            "project": {"key": project},
            "summary": title,
            "description": body,
            "issuetype": {"name": "Task"},
            self.repo_field: paths.get(repo, repo),
        }
        return self.api.call("POST", "/rest/api/2/issue", {"fields": fields})["key"]

    def link(self, key: str, blocker: str) -> None:
        """Jira reads this as: the inward issue blocks the outward one."""
        asked = {"type": {"name": "Blocks"}, "inwardIssue": {"key": blocker}, "outwardIssue": {"key": key}}
        try:
            self.api.call("POST", "/rest/api/2/issueLink", asked)
        except NotFound as e:
            raise ServiceError("Jira has no Blocks link", service=self.name) from e

    def add_label(self, key: str, label: str) -> None:
        changes = [{"add": label}]
        if label.startswith(STATUS_PREFIX):
            old = other_statuses(self.get(key).labels, label)
            changes = [{"remove": x} for x in old] + changes
        self._call("PUT", key, body={"update": {"labels": changes}})

    def remove_label(self, key: str, label: str) -> None:
        self._call("PUT", key, body={"update": {"labels": [{"remove": label}]}})

    def assign(self, key: str, user: str) -> None:
        self._call("PUT", key, "/assignee", {"name": user})

    def comment(self, key: str, text: str) -> None:
        self._call("POST", key, "/comment", {"body": text})

    def comments(self, key: str) -> list[dict]:
        found = self._call("GET", key, "/comment", maxResults="1000")["comments"]
        return [
            {"id": f"jira-{c['id']}", "at": timestamp(c["created"]), "author": c["author"]["name"], "text": c["body"]}
            for c in found
        ]
