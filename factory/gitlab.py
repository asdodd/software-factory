"""GitLab branches and merge requests (REST v4)."""

import urllib.parse
from collections.abc import Iterator

from factory.remote import Issue, Rest, ask, timestamp
from factory.tracker import CI, Branch, MergeRequest

STATES = {"opened": "open", "locked": "open", "merged": "merged", "closed": "closed"}
PASSED = ("success", "skipped", "manual")
QUEUED = ("created", "waiting_for_resource", "preparing", "pending", "waiting_for_callback", "scheduled")
DEVELOPER = 30
ASKED = "requested changes"


def connection(settings: dict) -> Rest:
    return Rest(settings["url"], settings.get("token_env", "GITLAB_TOKEN"), "PRIVATE-TOKEN", "", name="GitLab")


class GitLabCode:
    name = "GitLab"

    @classmethod
    def connect(cls, settings: dict, code: dict) -> "GitLabCode":
        return cls(connection(settings), settings["projects"])

    def problems(self) -> Iterator[Issue]:
        yield from ask(self.api, "/api/v4/user", {f"repo {name}": self._base(name) for name in self.projects})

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
