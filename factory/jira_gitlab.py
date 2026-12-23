"""Jira tickets (Data Center, REST v2) with GitLab branches and merge requests (REST v4)."""

import re
import urllib.parse
from functools import cached_property

from factory.remote import PAGE, HostedTracker, NotFound, Rest, timestamp
from factory.tracker import CI, READY, STATUS_PREFIX, UNRANKED, Branch, MergeRequest, Ticket, TicketGone

STATES = {"opened": "open", "locked": "open", "merged": "merged", "closed": "closed"}
PASSED = ("success", "skipped", "manual")
QUEUED = ("created", "waiting_for_resource", "preparing", "pending", "waiting_for_callback", "scheduled")
DEVELOPER = 30
ASKED = "requested changes"


class JiraIssues:
    def __init__(self, api: Rest, repo_field: str, projects: dict[str, str], text_fields: list[str]):
        self.api = api
        self.text_fields = ["summary", "description", *text_fields]
        self.repo_field = repo_field
        self.names = {path: name for name, path in projects.items()}
        self.fields = ",".join(["labels", "assignee", "status", "priority", "created", repo_field, *self.text_fields])

    @cached_property
    def _ranks(self) -> dict[str, int]:
        """Each priority's place in Jira's own order, most urgent first."""
        return {p["name"]: i for i, p in enumerate(self.api.call("GET", "/rest/api/2/priority"))}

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
        return Ticket(key=raw["key"], repos=self._repos(f.get(self.repo_field)), labels=frozenset(f["labels"]),
                      closed=f["status"]["statusCategory"]["key"] == "done", merged=False,
                      assignee=f["assignee"]["name"] if f.get("assignee") else None,
                      text="\n".join(str(f.get(name) or "") for name in self.text_fields),
                      url=f"{self.api.url}/browse/{raw['key']}", title=f.get("summary") or "",
                      status=f["status"].get("name", ""), priority=priority,
                      rank=self._ranks.get(priority, UNRANKED) if priority else UNRANKED,
                      created=timestamp(f["created"]) if f.get("created") else 0)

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
        self.developers: dict[str, set[str]] = {}

    def _base(self, repo: str) -> str:
        return f"/api/v4/projects/{urllib.parse.quote(self.projects[repo], safe='')}"

    def mrs_from(self, repo: str, branch: str) -> list[MergeRequest]:
        found = self.api.pages(f"{self._base(repo)}/merge_requests", source_branch=branch, state="all",
                               with_merge_status_recheck="true")
        return [MergeRequest(repo, mr["iid"], STATES[mr["state"]], mr["sha"], mr.get("has_conflicts", False),
                             mr.get("web_url", ""), branch)
                for mr in found]

    def branches(self, repo: str, prefix: str) -> list[Branch]:
        found = self.api.pages(f"{self._base(repo)}/repository/branches", search=f"^{prefix}")
        return [Branch(repo, b["name"], b.get("web_url", "")) for b in found]

    def _can_push(self, repo: str, user: str) -> bool:
        if repo not in self.developers:
            members = self.api.pages(f"{self._base(repo)}/members/all")
            self.developers[repo] = {m["username"] for m in members if m["access_level"] >= DEVELOPER}
        return user in self.developers[repo]

    def activity(self, mr: MergeRequest, since: float) -> list[dict]:
        found = []
        for thread in self.api.pages(f"{self._base(mr.repo)}/merge_requests/{mr.number}/discussions"):
            for n in thread["notes"]:
                at = timestamp(n["created_at"])
                if at <= since or n.get("resolved") or (n["system"] and n["body"] != ASKED):
                    continue
                spot = n.get("position") or {}
                event = {"id": f"note-{n['id']}", "at": at, "author": n["author"]["username"], "text": n["body"],
                         "thread": thread["id"], "reviewer": self._can_push(mr.repo, n["author"]["username"])}
                path = spot.get("new_path") or spot.get("old_path")
                if path:
                    event["where"] = f"{path}:{spot.get('new_line') or spot.get('old_line')}"
                found.append(event)
        return found

    def conflict(self, mr: MergeRequest) -> bool | None:
        return mr.conflict

    def ci(self, mr: MergeRequest) -> CI | None:
        """The MR's newest pipeline. One for an older commit doesn't count; a merged-results one has its own commit."""
        run = self.api.call("GET", f"{self._base(mr.repo)}/merge_requests/{mr.number}").get("head_pipeline")
        if not run or (run["sha"] != mr.sha and not run["ref"].startswith("refs/merge-requests/")):
            return None
        started = timestamp(run["created_at"])
        status = "passed" if run["status"] in PASSED else run["status"]
        if status not in ("passed", "failed", "canceled"):
            return CI(str(run["id"]), "running", started, queued=run["status"] in QUEUED)
        finished = timestamp(run.get("finished_at") or run["updated_at"])
        return CI(f"{run['id']}-{finished}", status, started, finished, run.get("web_url", ""))


def jira_gitlab_tracker(cfg: dict) -> HostedTracker:
    jira, gitlab = cfg["jira"], cfg["gitlab"]
    issues = JiraIssues(Rest(jira["url"], jira.get("token_env", "JIRA_TOKEN"), name="Jira"),
                        jira["repo_field"], cfg["projects"], jira.get("text_fields", []))
    api = Rest(gitlab["url"], gitlab.get("token_env", "GITLAB_TOKEN"), header="PRIVATE-TOKEN", prefix="",
               name="GitLab")
    return HostedTracker(issues, GitLabCode(api, cfg["projects"]))
