"""Bitbucket branches and pull requests, of Data Center and of Cloud. It has no tickets of its own."""

import re
import urllib.parse
from abc import abstractmethod
from collections.abc import Iterator, Sequence
from functools import partial
from typing import Any, Self

from factory.ci import listed_ci
from factory.remote import (
    NO_REVIEWERS,
    PAGE,
    RECENT,
    Branches,
    Denied,
    Issue,
    NotFound,
    Rest,
    Result,
    ask,
    by_repo,
    one_run,
    patch_lines,
    submodules,
    timestamp,
)
from factory.tracker import CI, STATUS_PREFIX, Branch, Budget, JobProgress, MergeRequest, ServiceError

STATES = {"OPEN": "open", "MERGED": "merged", "DECLINED": "closed"}
BUILDS = {"SUCCESSFUL": "passed", "FAILED": "failed", "CANCELLED": "canceled", "STOPPED": "canceled"}
NOT_SAID = ("PENDING", "RESOLVED")
CLOUD_URL = "https://api.bitbucket.org/2.0"
CLOUD_HOST = "bitbucket.org"
CLOUD_STATES = {**STATES, "SUPERSEDED": "closed"}
PAGELEN = 50
HASH_LENGTH = 40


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


class Bitbucket(Branches):
    """What Data Center and Cloud share: builds on a commit, and who counts as a reviewer."""

    name = "Bitbucket"
    default_url = ""

    @classmethod
    def connect(cls, settings: dict, code: dict) -> Self:
        url = settings.get("url", cls.default_url) if cls.default_url else settings["url"]
        api = Rest(url, settings.get("token_env", "BITBUCKET_TOKEN"), name=cls.name)
        return cls(api, settings["projects"])

    def whoami(self) -> str:
        return ""

    def may_open_mrs(self, repo: str) -> bool | None:
        return None

    def has_user(self, name: str) -> None:
        """Only an admin may ask that."""

    def __init__(self, api: Rest, projects: dict[str, str]):
        self.api = api
        self.projects = projects
        self.writers: dict[str, set[str]] = {}

    def budget(self) -> Budget:
        return self.api.budget

    def _home(self, repo: str) -> tuple[str, str]:
        """(project key or workspace, repo slug), from a path such as PROJ/portal."""
        project, _, slug = self.projects[repo].partition("/")
        return urllib.parse.quote(project), urllib.parse.quote(slug)

    @abstractmethod
    def _recent(self, repo: str) -> dict[int, str]:
        """A stamp by number for each of the pull requests that changed last."""

    @abstractmethod
    def _builds(self, mr: MergeRequest) -> list[dict]: ...

    @abstractmethod
    def _result(self, build: dict[str, Any]) -> Result: ...

    @abstractmethod
    def _writers(self, repo: str) -> set[str]:
        """The accounts that may push to the repo."""

    def updated(self, mrs: Sequence[MergeRequest]) -> dict[str, str]:
        found = {}
        for repo, mine in by_repo(mrs).items():
            recent = self._recent(repo)
            for mr in mine:
                if mr.number not in recent and mr.state != "open":
                    continue
                builds = self._builds(mr) if mr.state == "open" else []
                done = sorted(f"{b['key']}={b['state']}" for b in builds if b["state"] in BUILDS)
                found[str(mr)] = f"{recent.get(mr.number)} {','.join(done)}"
        return found

    def failed_logs(self, mr: MergeRequest) -> list[tuple[str, str]]:
        """A link to each failed build, since a build's status carries no log."""
        return [
            (b.get("name") or b["key"], f"{b.get('description') or ''}\n{b.get('url') or ''}".strip())
            for b in self._builds(mr)
            if b["state"] == "FAILED"
        ]

    def ci(self, mr: MergeRequest) -> CI | None:
        """Every build reported on the commit, as one run."""
        return one_run(mr.sha, [self._result(b) for b in self._builds(mr)])

    def progress(self, mr: MergeRequest) -> list[JobProgress]:
        return []

    def _can_push(self, repo: str, user: str) -> bool:
        if repo not in self.writers:
            self.writers[repo] = self._writers(repo)
        return user in self.writers[repo]

    def _news(self, mr: MergeRequest, found: dict[str, dict], since: float) -> list[dict]:
        return [
            {"id": name, **event, "reviewer": self._can_push(mr.repo, event["author"])}
            for name, event in found.items()
            if event["at"] > since
        ]


class BitbucketCode(Bitbucket):
    """Bitbucket Data Center."""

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

    def said(self, mr: MergeRequest) -> list[tuple[str, str]]:
        found = []
        for item in self._values(f"{self._base(mr.repo)}/pull-requests/{mr.number}/activities"):
            if item["action"] != "COMMENTED":
                continue
            top = item["comment"]
            spot = item.get("commentAnchor") or top.get("anchor") or {}
            where = f"{spot['path']}:{spot.get('line')}" if spot.get("path") else ""
            found.append((where, top["text"]))
        return found

    def diff(self, mr: MergeRequest) -> dict[str, dict[int, int | None]]:
        answer = self.api.call("GET", f"{self._base(mr.repo)}/pull-requests/{mr.number}/diff")
        found: dict[str, dict[int, int | None]] = {}
        for one in answer["diffs"]:
            if not one.get("destination"):
                continue
            lines = found.setdefault(one["destination"]["toString"], {})
            for hunk in one.get("hunks", []):
                for part in hunk["segments"]:
                    if part["type"] != "REMOVED":
                        for line in part["lines"]:
                            lines[line["destination"]] = None if part["type"] == "ADDED" else line["source"]
        return found

    def note_line(self, mr: MergeRequest, text: str, path: str, line: int, old: int | None) -> None:
        anchor = {"path": path, "line": line, "lineType": "ADDED" if old is None else "CONTEXT", "fileType": "TO"}
        self.api.call(
            "POST", f"{self._base(mr.repo)}/pull-requests/{mr.number}/comments", {"text": text, "anchor": anchor}
        )

    def _recent(self, repo: str) -> dict[int, str]:
        page = self.api.call("GET", f"{self._base(repo)}/pull-requests", state="ALL", order="NEWEST", limit=RECENT)
        found = {}
        for raw in page["values"]:
            said = raw.get("properties", {})
            found[raw["id"]] = f"{raw.get('updatedDate')} {said.get('commentCount')} {said.get('openTaskCount')}"
        return found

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

    def mark(self, mr: MergeRequest, status: str, prefix: str = STATUS_PREFIX) -> None:
        """Its pull requests have no labels."""

    def description(self, mr: MergeRequest) -> str:
        return self.api.call("GET", f"{self._base(mr.repo)}/pull-requests/{mr.number}").get("description") or ""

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

    def _writers(self, repo: str) -> set[str]:
        project, _, slug = self.projects[repo].partition("/")
        root = "permission.1"
        users = self._values(
            "/rest/api/latest/users",
            **{root: "REPO_WRITE", f"{root}.projectKey": project, f"{root}.repositorySlug": slug},
        )
        return {u["name"] for u in users}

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
        return self._news(mr, found, since)

    def default_branch(self, repo: str) -> str:
        return self.api.call("GET", f"{self._base(repo)}/branches/default")["displayId"]

    def ci_files(self, mr: MergeRequest) -> bool:
        base = self._base(mr.repo)
        target = self.api.call("GET", f"{base}/pull-requests/{mr.number}")["toRef"]["latestCommit"]

        def listing(ref: str, folder: str) -> list[str]:
            try:
                found = self.api.call("GET", f"{base}/browse/{folder}", at=ref, limit=1000)["children"]["values"]
            except NotFound:
                return []
            return [f"{folder}/{one['path']['toString']}".lstrip("/") for one in found]

        return any(listed_ci(partial(listing, ref)) for ref in (target, mr.sha))

    def head(self, repo: str) -> str:
        """The newest commit on the default branch."""
        return self.api.call("GET", f"{self._base(repo)}/commits", limit=1)["values"][0]["id"]

    def conflict(self, mr: MergeRequest) -> bool | None:
        """None while Bitbucket is still working it out."""
        answer = self.api.call("GET", f"{self._base(mr.repo)}/pull-requests/{mr.number}/merge")
        return None if answer.get("outcome") == "UNKNOWN" else bool(answer["conflicted"])

    def _builds(self, mr: MergeRequest) -> list[dict]:
        return self._values(f"/rest/build-status/latest/commits/{mr.sha}")

    def _result(self, build: dict[str, Any]) -> Result:
        started = build.get("createdDate") or build.get("dateAdded")
        finished = build.get("updatedDate") or started
        return _result(build, started / 1000 if started else None, finished / 1000 if finished else None)


class BitbucketCloudCode(Bitbucket):
    """Bitbucket Cloud, REST API 2.0. Its accounts are named by uuid, which unlike a display name nobody can copy."""

    default_url = CLOUD_URL

    def __init__(self, api: Rest, projects: dict[str, str]):
        super().__init__(api, projects)
        self.hashes: dict[str, str] = {}
        self.main: dict[str, str] = {}

    def problems(self) -> Iterator[Issue]:
        if not self.projects:
            return
        needed = {f"repo {self.projects[name]}": self._base(name) for name in self.projects}
        refused = list(ask(self.api, next(iter(needed.values())), needed))
        yield from refused
        if refused:
            return
        for name in self.projects:
            try:
                self.api.call("GET", self._permissions(name), pagelen=PAGELEN)
            except Denied:
                yield Issue(
                    text=f"{NO_REVIEWERS} in {self.projects[name]}",
                    fix="Bitbucket only tells a repository's admin who can push. Give the token that permission.",
                    stops=[],
                )

    def repos_in(self, where: str) -> list[tuple[str, bool]]:
        """Cloud archives no repos."""
        workspace, _, slug = where.partition("/")
        base = f"/repositories/{urllib.parse.quote(workspace)}"
        if not slug:
            return [(raw["full_name"], False) for raw in self._values(base)]
        base = f"{base}/{urllib.parse.quote(slug)}"
        raw = self.api.call("GET", base)
        home = (raw["full_name"], False)
        try:
            tip = self._tip(base, raw["mainbranch"]["name"])
            modules = self.api.text(f"{base}/src/{tip}/.gitmodules")
        except NotFound:
            return [home]
        return [home, *submodules(modules, home[0], CLOUD_HOST)]

    def whoami(self) -> str:
        return self.api.call("GET", "/user")["uuid"]

    def _base(self, repo: str) -> str:
        workspace, slug = self._home(repo)
        return f"/repositories/{workspace}/{slug}"

    def _values(self, path: str, **params: Any) -> list[dict]:
        """Every page. The token goes along only to a next page at the same address."""
        page = self.api.call("GET", path, pagelen=PAGELEN, **params)
        found = list(page["values"])
        while url := page.get("next"):
            if not url.startswith(f"{self.api.url}/"):
                raise ServiceError(f"{self.name} named a next page somewhere else", url, self.name)
            page = self.api.call("GET", url.removeprefix(self.api.url))
            found += page["values"]
        return found

    def _full(self, repo: str, short: str) -> str:
        """The whole hash, which git needs to fetch a commit. A pull request names only the start of it."""
        if len(short) >= HASH_LENGTH or not short:
            return short
        if short not in self.hashes:
            try:
                self.hashes[short] = self.api.call("GET", f"{self._base(repo)}/commit/{short}")["hash"]
            except NotFound:
                return short
        return self.hashes[short]

    def _pull(self, repo: str, raw: dict[str, Any]) -> MergeRequest:
        source, merged = raw["source"], raw.get("merge_commit") or {}
        return MergeRequest(
            repo,
            raw["id"],
            CLOUD_STATES[raw["state"]],
            self._full(repo, (source.get("commit") or {}).get("hash", "")),
            url=raw["links"]["html"]["href"],
            branch=source["branch"]["name"],
            base=raw["destination"]["branch"]["name"],
            merge_sha=self._full(repo, merged.get("hash", "")),
        )

    def mrs_from(self, repo: str, branch: str) -> list[MergeRequest]:
        found = self._values(
            f"{self._base(repo)}/pullrequests", state=list(CLOUD_STATES), q=f"source.branch.name = {_quoted(branch)}"
        )
        home = self.projects[repo].lower()
        return [
            self._pull(repo, pr)
            for pr in found
            if pr["source"]["branch"]["name"] == branch
            and (pr["source"].get("repository") or {}).get("full_name", "").lower() == home
        ]

    def find(self, repo: str, number: int) -> MergeRequest:
        return self._pull(repo, self.api.call("GET", f"{self._base(repo)}/pullrequests/{number}"))

    def open_mr(self, repo: str, branch: str, base: str, title: str, text: str, draft: bool = False) -> MergeRequest:
        return self._pull(
            repo,
            self.api.call(
                "POST",
                f"{self._base(repo)}/pullrequests",
                {
                    "title": title,
                    "description": text,
                    **({"draft": True} if draft else {}),
                    "source": {"branch": {"name": branch}},
                    "destination": {"branch": {"name": base}},
                },
            ),
        )

    def mark(self, mr: MergeRequest, status: str, prefix: str = STATUS_PREFIX) -> None:
        """Its pull requests have no labels."""

    def description(self, mr: MergeRequest) -> str:
        return self.api.call("GET", f"{self._base(mr.repo)}/pullrequests/{mr.number}").get("description") or ""

    def describe(self, mr: MergeRequest, text: str) -> None:
        """Sends the title, reviewers and draft state back too, so that none of them can be lost."""
        path = f"{self._base(mr.repo)}/pullrequests/{mr.number}"
        now = self.api.call("GET", path)
        self.api.call(
            "PUT",
            path,
            {
                "title": now["title"],
                "description": text,
                "reviewers": [{"uuid": r["uuid"]} for r in now.get("reviewers", [])],
                "draft": now.get("draft", False),
            },
        )

    def reply(self, mr: MergeRequest, text: str, thread: str | None) -> None:
        self.api.call(
            "POST",
            f"{self._base(mr.repo)}/pullrequests/{mr.number}/comments",
            {"content": {"raw": text}, **({"parent": {"id": int(thread)}} if thread else {})},
        )

    def branches(self, repo: str, prefix: str) -> list[Branch]:
        found = self._values(f"{self._base(repo)}/refs/branches", q=f"name ~ {_quoted(prefix)}")
        return [Branch(repo, b["name"], b["links"]["html"]["href"]) for b in found if b["name"].startswith(prefix)]

    def _tip(self, base: str, branch: str) -> str:
        return self.api.call("GET", f"{base}/refs/branches/{urllib.parse.quote(branch)}")["target"]["hash"]

    def _create_branch(self, repo: str, name: str, source: str) -> None:
        base = self._base(repo)
        self.api.call("POST", f"{base}/refs/branches", {"name": name, "target": {"hash": self._tip(base, source)}})

    def _remove_branch(self, repo: str, name: str) -> None:
        self.api.call("DELETE", f"{self._base(repo)}/refs/branches/{urllib.parse.quote(name)}")

    def default_branch(self, repo: str) -> str:
        return self.api.call("GET", self._base(repo))["mainbranch"]["name"]

    def ci_files(self, mr: MergeRequest) -> bool:
        base = self._base(mr.repo)
        target = self.api.call("GET", f"{base}/pullrequests/{mr.number}")["destination"]["commit"]["hash"]

        def listing(ref: str, folder: str) -> list[str]:
            try:
                found = self.api.call("GET", f"{base}/src/{ref}/{folder}", pagelen=100)["values"]
            except NotFound:
                return []
            return [one["path"] for one in found]

        return any(listed_ci(partial(listing, ref)) for ref in (target, mr.sha))

    def head(self, repo: str) -> str:
        """The newest commit on the default branch."""
        base = self._base(repo)
        if repo not in self.main:
            self.main[repo] = self.api.call("GET", base)["mainbranch"]["name"]
        return self._tip(base, self.main[repo])

    def conflict(self, mr: MergeRequest) -> bool | None:
        """None while Bitbucket can't say."""
        answer = self.api.call("GET", f"{self._base(mr.repo)}/pullrequests/{mr.number}/mergeability/checks")
        for check in answer["values"]:
            if check["type"] == "git_mergeability_check" and check.get("reason"):
                return check["reason"] != "clean"
        return None

    def said(self, mr: MergeRequest) -> list[tuple[str, str]]:
        found = []
        for one in self._values(f"{self._base(mr.repo)}/pullrequests/{mr.number}/comments"):
            spot = one.get("inline") or {}
            where = f"{spot['path']}:{spot.get('to')}" if spot.get("path") else ""
            if not one.get("deleted"):
                found.append((where, one["content"]["raw"]))
        return found

    def diff(self, mr: MergeRequest) -> dict[str, dict[int, int | None]]:
        base = self._base(mr.repo)
        raw = self.api.call("GET", f"{base}/pullrequests/{mr.number}")
        spec = f"{raw['source']['commit']['hash']}..{raw['destination']['commit']['hash']}"
        found = {}
        for part in re.split(r"^diff --git ", self.api.text(f"{base}/diff/{spec}?topic=true"), flags=re.MULTILINE):
            if name := re.search(r"^\+\+\+ b/(.+?)\t?$", part, re.MULTILINE):
                found[name[1]] = patch_lines(part[part.find("\n@@") + 1 :])
        return found

    def note_line(self, mr: MergeRequest, text: str, path: str, line: int, old: int | None) -> None:
        self.api.call(
            "POST",
            f"{self._base(mr.repo)}/pullrequests/{mr.number}/comments",
            {"content": {"raw": text}, "inline": {"path": path, "to": line}},
        )

    def _recent(self, repo: str) -> dict[int, str]:
        page = self.api.call(
            "GET", f"{self._base(repo)}/pullrequests", state=list(CLOUD_STATES), sort="-updated_on", pagelen=PAGELEN
        )
        return {
            raw["id"]: f"{raw.get('updated_on')} {raw.get('comment_count')} {raw.get('task_count')}"
            for raw in page["values"]
        }

    def _builds(self, mr: MergeRequest) -> list[dict]:
        return self._values(f"{self._base(mr.repo)}/commit/{mr.sha}/statuses")

    def _result(self, build: dict[str, Any]) -> Result:
        started, finished = build.get("created_on"), build.get("updated_on")
        return _result(build, timestamp(started) if started else None, timestamp(finished) if finished else None)

    def _permissions(self, repo: str) -> str:
        workspace, slug = self._home(repo)
        return f"/workspaces/{workspace}/permissions/repositories/{slug}"

    def _writers(self, repo: str) -> set[str]:
        """Nobody, when the token may not ask: a reviewer's word can change code, so it has to be shown."""
        try:
            found = self._values(self._permissions(repo))
        except Denied:
            return set()
        return {one["user"]["uuid"] for one in found if one["permission"] in ("write", "admin")}

    def activity(self, mr: MergeRequest, since: float) -> list[dict]:
        """Open comments with their replies, and requests for changes, each once."""
        path = f"{self._base(mr.repo)}/pullrequests/{mr.number}"
        comments = {c["id"]: c for c in self._values(f"{path}/comments")}
        found: dict[str, dict] = {}
        for comment in comments.values():
            top, resolved = comment, bool(comment.get("resolution"))
            while (parent := top.get("parent")) and parent["id"] in comments:
                top = comments[parent["id"]]
                resolved = resolved or bool(top.get("resolution"))
            if resolved or comment.get("deleted") or comment.get("pending"):
                continue
            spot = comment.get("inline") or top.get("inline") or {}
            line = spot.get("to") or spot.get("from")
            found[f"comment-{comment['id']}"] = {
                "at": timestamp(comment["created_on"]),
                "author": comment["user"]["uuid"],
                "text": comment["content"]["raw"],
                "thread": str(top["id"]),
                **({"where": f"{spot['path']}:{line}"} if spot.get("path") else {}),
            }
        for one in self.api.call("GET", path).get("participants", []):
            if one.get("state") == "changes_requested" and one.get("participated_on"):
                user = one["user"]["uuid"]
                found[f"review-{user}-{one['participated_on']}"] = {
                    "at": timestamp(one["participated_on"]),
                    "author": user,
                    "text": "Requested changes.",
                }
        return sorted(self._news(mr, found, since), key=lambda e: e["at"])


def _result(build: dict[str, Any], started: float | None, finished: float | None) -> Result:
    return Result(build.get("name") or build["key"], BUILDS.get(build["state"], "running"), started, finished)


def _open(comment: dict[str, Any]) -> Iterator[dict]:
    """The comment and its replies, without what is resolved or not sent yet."""
    if comment.get("threadResolved") or comment.get("state") in NOT_SAID:
        return
    yield comment
    for reply in comment.get("comments", []):
        yield from _open(reply)


def _quoted(text: str) -> str:
    """A string in Bitbucket's query language."""
    escaped = text.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'
