"""Bitbucket branches and pull requests (Data Center). It has no tickets of its own."""

import urllib.parse
from collections.abc import Iterator, Sequence
from typing import Any

from factory.remote import PAGE, RECENT, Branches, Issue, NotFound, Rest, Result, ask, by_repo, one_run, submodules
from factory.tracker import CI, Branch, Budget, JobProgress, MergeRequest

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
        base=raw.get("toRef", {}).get("displayId", ""),
        merge_sha=raw.get("properties", {}).get("mergeCommit", {}).get("id", ""),
    )


class BitbucketCode(Branches):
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

    def repos_in(self, where: str) -> list[tuple[str, bool]]:
        project, _, slug = where.partition("/")
        base = f"/rest/api/latest/projects/{urllib.parse.quote(project)}/repos"
        if not slug:
            listed = self._values(base)
            return [(f"{raw['project']['key']}/{raw['slug']}", bool(raw.get("archived"))) for raw in listed]
        base = f"{base}/{urllib.parse.quote(slug)}"
        raw = self.api.call("GET", base)
        home = (f"{raw['project']['key']}/{raw['slug']}", bool(raw.get("archived")))
        try:
            modules = self.api.text(f"{base}/raw/.gitmodules")
        except NotFound:
            return [home]
        return [home, *submodules(modules, home[0], urllib.parse.urlsplit(self.api.url).hostname or "")]

    def budget(self) -> Budget:
        return self.api.budget

    def updated(self, mrs: Sequence[MergeRequest]) -> dict[str, str]:
        found = {}
        for repo, mine in by_repo(mrs).items():
            path = f"{self._base(repo)}/pull-requests"
            page = self.api.call("GET", path, state="ALL", order="NEWEST", limit=RECENT)
            raws = {raw["id"]: raw for raw in page["values"]}
            for mr in mine:
                if mr.number not in raws and mr.state != "open":
                    continue
                raw = raws.get(mr.number, {})
                said = raw.get("properties", {})
                builds = self._builds(mr) if mr.state == "open" else []
                done = sorted(f"{b['key']}={b['state']}" for b in builds if b["state"] in BUILDS)
                found[str(mr)] = (
                    f"{raw.get('updatedDate')} {said.get('commentCount')} {said.get('openTaskCount')} {','.join(done)}"
                )
        return found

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

    def _create_branch(self, repo: str, name: str, source: str) -> None:
        self.api.call("POST", f"{self._base(repo)}/branches", {"name": name, "startPoint": f"refs/heads/{source}"})

    def _remove_branch(self, repo: str, name: str) -> None:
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
