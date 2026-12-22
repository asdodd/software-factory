"""Jira tickets (Data Center, REST v2) with GitLab branches and merge requests (REST v4)."""

import re
import urllib.parse

from factory.remote import PAGE, HostedTracker, MergeRequest, NotFound, Rest, timestamp
from factory.tracker import READY, STATUS_PREFIX, Ticket, TicketGone

STATES = {"opened": "open", "locked": "open", "merged": "merged", "closed": "closed"}


class JiraIssues:
    def __init__(self, api: Rest, repo_field: str, projects: dict[str, str]):
        self.api = api
        self.repo_field = repo_field
        self.names = {path: name for name, path in projects.items()}
        self.fields = f"labels,assignee,status,{repo_field}"

    def _repos(self, value: object) -> tuple[str, ...]:
        if isinstance(value, dict):
            value = value.get("value", "")
        if isinstance(value, list):
            return tuple(dict.fromkeys(name for item in value for name in self._repos(item)))
        names = [x for x in re.split(r"[,\s]+", str(value or "")) if x]
        return tuple(dict.fromkeys(self.names.get(x, x) for x in names))

    def _ticket(self, raw: dict) -> Ticket:
        f = raw["fields"]
        return Ticket(key=raw["key"], repos=self._repos(f.get(self.repo_field)), labels=frozenset(f["labels"]),
                      closed=f["status"]["statusCategory"]["key"] == "done", merged=False,
                      assignee=f["assignee"]["name"] if f.get("assignee") else None)

    def ready(self) -> list[Ticket]:
        jql = f'labels = "{READY}" AND statusCategory != Done ORDER BY key'
        found: list[dict] = []
        while True:
            page = self.api.call("GET", "/rest/api/2/search", jql=jql, fields=self.fields, startAt=len(found),
                                 maxResults=PAGE)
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

    def add_label(self, key: str, label: str) -> None:
        changes = [{"add": label}]
        if label.startswith(STATUS_PREFIX):
            old = [x for x in sorted(self.get(key).labels) if x.startswith(STATUS_PREFIX) and x != label]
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
        return [{"id": f"jira-{c['id']}", "at": timestamp(c["created"]), "author": c["author"]["name"],
                 "text": c["body"]} for c in found]


class GitLabCode:
    def __init__(self, api: Rest, projects: dict[str, str]):
        self.api = api
        self.projects = projects

    def _base(self, repo: str) -> str:
        return f"/api/v4/projects/{urllib.parse.quote(self.projects[repo], safe='')}"

    def mrs_from(self, repo: str, branch: str) -> list[MergeRequest]:
        found = self.api.pages(f"{self._base(repo)}/merge_requests", source_branch=branch, state="all")
        return [MergeRequest(repo, mr["iid"], STATES[mr["state"]], mr["sha"],
                             timestamp(mr["merged_at"]) if mr.get("merged_at") else None) for mr in found]

    def branches(self, repo: str, prefix: str) -> list[str]:
        return [b["name"] for b in self.api.pages(f"{self._base(repo)}/repository/branches", search=f"^{prefix}")]

    def activity(self, mr: MergeRequest) -> list[dict]:
        base = f"{self._base(mr.repo)}/merge_requests/{mr.number}"
        notes = [{"id": f"note-{n['id']}", "kind": "mr_comment", "at": timestamp(n["created_at"]),
                  "author": n["author"]["username"], "text": n["body"]}
                 for n in self.api.pages(f"{base}/notes") if not n["system"]]
        ended = [p for p in self.api.pages(f"{base}/pipelines") if p["status"] in ("failed", "success")]
        return notes + [{"id": f"pipeline-{p['id']}-{p['status']}", "kind": "pipeline", "author": "gitlab",
                         "at": timestamp(p.get("updated_at") or p["created_at"]),
                         "text": f"{mr.repo} MR {mr.number} pipeline {p['id']}: {p['status']}"} for p in ended]


def jira_gitlab_tracker(cfg: dict) -> HostedTracker:
    jira, gitlab = cfg["jira"], cfg["gitlab"]
    issues = JiraIssues(Rest(jira["url"], jira.get("token_env", "JIRA_TOKEN")), jira["repo_field"], cfg["projects"])
    api = Rest(gitlab["url"], gitlab.get("token_env", "GITLAB_TOKEN"), header="PRIVATE-TOKEN", prefix="")
    return HostedTracker(issues, GitLabCode(api, cfg["projects"]))
