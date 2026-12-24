"""Bitbucket branches and pull requests (Data Center). It has no tickets of its own."""

import urllib.parse
from collections.abc import Iterator
from typing import Any

from factory.remote import PAGE, Issue, Rest, Result, ask, one_run
from factory.tracker import CI, Branch, JobProgress, MergeRequest

STATES = {"OPEN": "open", "MERGED": "merged", "DECLINED": "closed"}
BUILDS = {"SUCCESSFUL": "passed", "FAILED": "failed", "CANCELLED": "canceled"}
NOT_SAID = ("PENDING", "RESOLVED")


def _pull(repo: str, raw: dict[str, Any]) -> MergeRequest:
    return MergeRequest(
        repo,
        raw["id"],
        STATES[raw["state"]],
        raw["fromRef"]["latestCommit"],
        url=raw["links"]["self"][0]["href"],
        branch=raw["fromRef"]["displayId"],
    )


class BitbucketCode:
    name = "Bitbucket"

    @classmethod
    def connect(cls, settings: dict, code: dict) -> "BitbucketCode":
        api = Rest(settings["url"], settings.get("token_env", "BITBUCKET_TOKEN"), name=cls.name)
        return cls(api, settings["projects"])

    def __init__(self, api: Rest, projects: dict[str, str]):
        self.api = api
        self.projects = projects
        self.writers: dict[str, set[str]] = {}

    def problems(self) -> Iterator[Issue]:
        yield from ask(
            self.api,
            "/rest/api/latest/profile/recent/repos",
            {f"repo {self.projects[name]}": self._base(name) for name in self.projects},
        )

    def _home(self, repo: str) -> tuple[str, str]:
        """(project key, repo slug), from a path such as PROJ/portal."""
        project, _, slug = self.projects[repo].partition("/")
        return urllib.parse.quote(project), urllib.parse.quote(slug)

    def _base(self, repo: str) -> str:
        project, slug = self._home(repo)
        return f"/rest/api/latest/projects/{project}/repos/{slug}"

    def _values(self, path: str, **params: Any) -> list[dict]:
        found: list[dict] = []
        start = 0
        while True:
            page = self.api.call("GET", path, start=start, limit=PAGE, **params)
            found += page["values"]
            if page["isLastPage"]:
                return found
            start = page["nextPageStart"]

    def mrs_from(self, repo: str, branch: str) -> list[MergeRequest]:
        found = self._values(
            f"{self._base(repo)}/pull-requests", at=f"refs/heads/{branch}", direction="OUTGOING", state="ALL"
        )
        return [_pull(repo, pr) for pr in found if pr["fromRef"]["displayId"] == branch]

    def find(self, repo: str, number: int) -> MergeRequest:
        return _pull(repo, self.api.call("GET", f"{self._base(repo)}/pull-requests/{number}"))

    def open_mr(self, repo: str, branch: str, base: str, title: str, text: str, draft: bool = False) -> MergeRequest:
        project, _, slug = self.projects[repo].partition("/")
        home = {"slug": slug, "project": {"key": project}}
        return _pull(
            repo,
            self.api.call(
                "POST",
                f"{self._base(repo)}/pull-requests",
                {
                    "title": title,
                    "description": text,
                    **({"draft": True} if draft else {}),
                    "fromRef": {"id": f"refs/heads/{branch}", "repository": home},
                    "toRef": {"id": f"refs/heads/{base}", "repository": home},
                },
            ),
        )

    def describe(self, mr: MergeRequest, text: str) -> None:
        """Sends the title and reviewers back too: Bitbucket replaces what an update leaves out."""
        path = f"{self._base(mr.repo)}/pull-requests/{mr.number}"
        now = self.api.call("GET", path)
        self.api.call(
            "PUT",
            path,
            {
                "version": now["version"],
                "title": now["title"],
                "description": text,
                "reviewers": [{"user": {"name": r["user"]["name"]}} for r in now["reviewers"]],
            },
        )

    def reply(self, mr: MergeRequest, text: str, thread: str | None) -> None:
        self.api.call(
            "POST",
            f"{self._base(mr.repo)}/pull-requests/{mr.number}/comments",
            {"text": text, **({"parent": {"id": int(thread)}} if thread else {})},
        )

    def failed_logs(self, mr: MergeRequest) -> list[tuple[str, str]]:
        """Bitbucket keeps no logs, so a link to each failed build."""
        return [
            (b.get("name") or b["key"], f"{b.get('description') or ''}\n{b.get('url') or ''}".strip())
            for b in self._builds(mr)
            if b["state"] == "FAILED"
        ]

    def branches(self, repo: str, prefix: str) -> list[Branch]:
        found = self._values(f"{self._base(repo)}/branches", filterText=prefix)
        project, slug = self._home(repo)
        site = f"{self.api.url}/projects/{project}/repos/{slug}/browse?at="
        return [
            Branch(repo, b["displayId"], site + urllib.parse.quote(b["id"], safe=""))
            for b in found
            if b["displayId"].startswith(prefix)
        ]

    def move_branch(self, repo: str, old: str, new: str) -> None:
        """Safe to repeat: a move that got halfway, or all the way, is finished or left alone."""
        have = {b.name for b in [*self.branches(repo, old), *self.branches(repo, new)]}
        if new not in have:
            self.api.call("POST", f"{self._base(repo)}/branches", {"name": new, "startPoint": f"refs/heads/{old}"})
        if old in have:
            self.delete_branch(repo, old)

    def delete_branch(self, repo: str, name: str) -> None:
        if any(b.name == name for b in self.branches(repo, name)):
            path = self._base(repo).replace("/rest/api/", "/rest/branch-utils/", 1)
            self.api.call("DELETE", f"{path}/branches", {"name": f"refs/heads/{name}"})

    def _can_push(self, repo: str, user: str) -> bool:
        if repo not in self.writers:
            project, _, slug = self.projects[repo].partition("/")
            root = "permission.1"
            users = self._values(
                "/rest/api/latest/users",
                **{root: "REPO_WRITE", f"{root}.projectKey": project, f"{root}.repositorySlug": slug},
            )
            self.writers[repo] = {u["name"] for u in users}
        return user in self.writers[repo]

    def activity(self, mr: MergeRequest, since: float) -> list[dict]:
        """Open comments with their replies, and requests for changes, each once."""
        found: dict[str, dict] = {}
        for item in self._values(f"{self._base(mr.repo)}/pull-requests/{mr.number}/activities"):
            if item["action"] == "REVIEWED":
                found[f"activity-{item['id']}"] = {
                    "at": item["createdDate"] / 1000,
                    "author": item["user"]["name"],
                    "text": "Requested changes.",
                }
            elif item["action"] == "COMMENTED":
                top = item["comment"]
                spot = item.get("commentAnchor") or top.get("anchor") or {}
                where = {"where": f"{spot['path']}:{spot.get('line')}"} if spot.get("path") else {}
                for comment in _open(top):
                    found[f"comment-{comment['id']}"] = {
                        "at": comment["createdDate"] / 1000,
                        "author": comment["author"]["name"],
                        "text": comment["text"],
                        "thread": str(top["id"]),
                        **where,
                    }
        return [
            {"id": name, **event, "reviewer": self._can_push(mr.repo, event["author"])}
            for name, event in found.items()
            if event["at"] > since
        ]

    def head(self, repo: str) -> str:
        """The newest commit on the default branch."""
        return self.api.call("GET", f"{self._base(repo)}/commits", limit=1)["values"][0]["id"]

    def conflict(self, mr: MergeRequest) -> bool | None:
        """None while Bitbucket is still working it out."""
        answer = self.api.call("GET", f"{self._base(mr.repo)}/pull-requests/{mr.number}/merge")
        return None if answer.get("outcome") == "UNKNOWN" else bool(answer["conflicted"])

    def ci(self, mr: MergeRequest) -> CI | None:
        """Every build reported on the commit, as one run."""
        return one_run(mr.sha, [_result(b) for b in self._builds(mr)])

    def progress(self, mr: MergeRequest) -> list[JobProgress]:
        return []

    def _builds(self, mr: MergeRequest) -> list[dict]:
        return self._values(f"/rest/build-status/latest/commits/{mr.sha}")


def _open(comment: dict[str, Any]) -> Iterator[dict]:
    """The comment and its replies, without what is resolved or not sent yet."""
    if comment.get("threadResolved") or comment.get("state") in NOT_SAID:
        return
    yield comment
    for reply in comment.get("comments", []):
        yield from _open(reply)


def _result(build: dict[str, Any]) -> Result:
    started = build.get("createdDate") or build.get("dateAdded")
    finished = build.get("updatedDate") or started
    return Result(
        build.get("name") or build["key"],
        BUILDS.get(build["state"], "running"),
        started / 1000 if started else None,
        finished / 1000 if finished else None,
    )
