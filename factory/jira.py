"""Jira tickets (Data Center, REST v2)."""

import json
import urllib.parse
from collections.abc import Iterator, Sequence
from functools import cached_property

from factory.remote import PAGE, Issue, NotFound, Rest, ask, oldest_first, timestamp
from factory.tracker import READY, UNRANKED, Budget, ServiceError, Ticket, TicketGone


def _blockers(links: list[dict]) -> Iterator[str]:
    """The issues an "is blocked by" link names that are not done."""
    for link in links:
        other = link.get("inwardIssue")
        if not other or link["type"]["inward"].lower() != "is blocked by":
            continue
        status = other.get("fields", {}).get("status") or {}
        if status.get("statusCategory", {}).get("key") != "done":
            yield other["key"]


FILLED = {"project", "issuetype", "summary", "description", "reporter"}
"""What a new ticket gets here, and the reporter, which Jira fills in itself."""


def _project(key: str) -> str:
    return f"/rest/api/2/project/{urllib.parse.quote(key, safe='')}"


class JiraIssues:
    name = "Jira"

    @classmethod
    def connect(cls, settings: dict, code: dict) -> "JiraIssues":
        api = Rest(settings["url"], settings.get("token_env", "JIRA_TOKEN"), name=cls.name)
        return cls(api, settings.get("text_fields", []))

    def has_user(self, name: str) -> bool:
        try:
            self.api.call("GET", "/rest/api/2/user", username=name)
        except NotFound:
            return False
        return True

    def whoami(self) -> str:
        return self.api.call("GET", "/rest/api/2/myself")["name"]

    def my_projects(self) -> list[str]:
        jql = "assignee = currentUser() AND statusCategory != Done ORDER BY updated DESC"
        keys: list[str] = []
        while True:
            page = self.api.call(
                "GET", "/rest/api/2/search", jql=jql, fields="project", startAt=len(keys), maxResults=PAGE
            )
            keys += [issue["key"] for issue in page["issues"]]
            if not page["issues"] or len(keys) >= page["total"]:
                return sorted({key.rpartition("-")[0] for key in keys})

    def problems(self, projects: list[str]) -> Iterator[Issue]:
        found = list(ask(self.api, "/rest/api/2/myself", {f"project {p}": _project(p) for p in projects}))
        yield from found
        about = {issue.get("about") for issue in found}
        if None not in about:
            yield from (one for p in projects if f"project {p}" not in about for one in self._new_ticket_problems(p))

    def _new_ticket_problems(self, project: str) -> Iterator[Issue]:
        """Why the factory couldn't make a ticket here. Working on those that are there needs none of it."""
        still = "It still works on the tickets that are there."
        try:
            kind = self._type(project)
            needed = self._required(project, kind["id"])
        except NotFound:
            return
        except ServiceError as e:
            text, fix = f"Jira doesn't say what a new ticket in {project} needs", f"{e.short}. {still}"
        else:
            if not needed:
                return
            text = f"The factory can't make tickets in {project}: Jira also asks for {', '.join(needed)}"
            fix = f"Make that optional for the type {kind['name']} in Jira, or give it a default. {still}"
        yield Issue(text=text, fix=fix, stops=[], about=f"project {project}", noted=True)

    def _type(self, project: str) -> dict:
        """Task where the project has it, and otherwise its first type that stands alone. An epic is the last choice."""
        kinds = [kind for kind in self.api.call("GET", _project(project)).get("issueTypes", []) if not kind["subtask"]]
        if not kinds:
            raise ServiceError(f"{project} has no type for a new ticket", service=self.name)
        return min(kinds, key=lambda kind: {"task": 0, "epic": 2}.get(kind["name"].lower(), 1))

    def _required(self, project: str, kind: str) -> list[str]:
        """The fields somebody has to fill in. A Jira before 8.4 has no such list, which is a NotFound."""
        path = f"/rest/api/2/issue/createmeta/{urllib.parse.quote(project, safe='')}/issuetypes/{kind}"
        fields: list[dict] = []
        while True:
            page = self.api.call("GET", path, startAt=len(fields), maxResults=PAGE)
            fields += page["values"]
            if not page["values"] or len(fields) >= page.get("total", 0):
                break
        return [
            field["name"]
            for field in fields
            if field["required"] and not field.get("hasDefaultValue") and field["fieldId"] not in FILLED
        ]

    def __init__(self, api: Rest, text_fields: list[str]):
        self.api = api
        self.text_fields = ["summary", "description", *text_fields]
        self.fields = ",".join(["labels", "assignee", "status", "priority", "created", "issuelinks", *self.text_fields])

    @cached_property
    def _ranks(self) -> dict[str, int]:
        """Each priority's place in Jira's own order, most urgent first. Empty where Jira doesn't show it."""
        try:
            return {p["name"]: i for i, p in enumerate(self.api.call("GET", "/rest/api/2/priority"))}
        except NotFound:
            return {}

    def _ticket(self, raw: dict) -> Ticket:
        f = raw["fields"]
        priority = (f.get("priority") or {}).get("name", "")
        return Ticket(
            key=raw["key"],
            repos=(),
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

    def ready(self, label: str = READY) -> list[Ticket]:
        return self._search(f'labels = "{label}" AND statusCategory != Done ORDER BY key')

    def completed(self, label: str, user: str, every: bool) -> list[Ticket]:
        return self._search(f'labels = "{label}" AND assignee = {json.dumps(user)} ORDER BY updated DESC', every)

    def _search(self, jql: str, every: bool = True) -> list[Ticket]:
        found: list[dict] = []
        while True:
            page = self.api.call(
                "GET", "/rest/api/2/search", jql=jql, fields=self.fields, startAt=len(found), maxResults=PAGE
            )
            found += page["issues"]
            if not page["issues"] or len(found) >= page["total"] or not every:
                return [self._ticket(raw) for raw in found]

    def search(self, projects: list[str], words: list[str]) -> list[Ticket]:
        held = ", ".join(map(json.dumps, projects))
        said = " OR ".join(f"text ~ {json.dumps(word)}" for word in words)
        jql = f"project in ({held}) AND statusCategory != Done AND ({said}) ORDER BY updated DESC"
        return self._search(jql, every=False)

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

    def create(self, project: str, title: str, body: str) -> str:
        try:
            kind = self._type(project)
        except NotFound as e:
            raise ServiceError(f"Jira doesn't show project {project}", str(e), self.name) from e
        fields = {
            "project": {"key": project},
            "summary": title,
            "description": body,
            "issuetype": {"id": kind["id"]},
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
        self._call("PUT", key, body={"update": {"labels": [{"add": label}]}})

    def remove_label(self, key: str, label: str) -> None:
        self._call("PUT", key, body={"update": {"labels": [{"remove": label}]}})

    def assign(self, key: str, user: str) -> None:
        self._call("PUT", key, "/assignee", {"name": user})

    def comment(self, key: str, text: str) -> None:
        self._call("POST", key, "/comment", {"body": text})

    def comments(self, key: str) -> list[dict]:
        found: list[dict] = []
        while True:
            start = str(len(found))
            page = self._call("GET", key, "/comment", startAt=start, maxResults="1000", orderBy="created")
            found += page["comments"]
            if not page["comments"] or len(found) >= page.get("total", 0):
                break
        return [
            {"id": f"jira-{c['id']}", "at": timestamp(c["created"]), "author": c["author"]["name"], "text": c["body"]}
            for c in oldest_first(found)
        ]
