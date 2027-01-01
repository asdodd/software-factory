"""GitHub issues as tickets, and GitHub pull requests as MRs."""

import base64
import urllib.parse
from collections.abc import Iterator, Sequence
from functools import partial
from typing import Any

from factory.ci import listed_ci
from factory.remote import (
    PAGE,
    RECENT,
    Branches,
    Homes,
    Issue,
    NotFound,
    Rest,
    Result,
    ask,
    by_repo,
    oldest_first,
    one_run,
    patch_lines,
    submodules,
    timestamp,
)
from factory.tracker import (
    CI,
    READY,
    STATUS_PREFIX,
    Branch,
    Budget,
    JobProgress,
    MergeRequest,
    ServiceError,
    Ticket,
    TicketGone,
    other_statuses,
)

TEAM = ("OWNER", "MEMBER", "COLLABORATOR")
FAILED = ("failure", "timed_out", "startup_failure", "action_required")


def connection(settings: dict) -> Rest:
    return Rest(settings.get("url", "https://api.github.com"), settings.get("token_env", "GITHUB_TOKEN"), name="GitHub")


def _whoami(api: Rest) -> str:
    user = api.call("GET", "/user")
    return "" if user.get("type") == "Bot" else user["login"]


def _has_user(api: Rest, name: str) -> bool:
    try:
        api.call("GET", f"/users/{urllib.parse.quote(name, safe='')}")
    except NotFound:
        return False
    return True


class GitHubIssues:
    name = "GitHub"

    @classmethod
    def connect(cls, settings: dict, code: dict) -> "GitHubIssues":
        return cls(connection(settings), Homes.from_settings(settings, code, "GH"))

    def __init__(self, api: Rest, homes: Homes):
        self.api = api
        self.homes = homes
        self.links: dict[str, tuple[str, list[str]]] = {}

    def has_user(self, name: str) -> bool:
        return _has_user(self.api, name)

    def whoami(self) -> str:
        return _whoami(self.api)

    def my_projects(self) -> list[str]:
        return []

    def problems(self, projects: list[str]) -> Iterator[Issue]:
        yield from self.homes.problems(projects)
        yield from self.homes.shown(self.api, "/user", lambda path: f"/repos/{path}")

    def _path(self, key: str) -> str:
        path, number = self.homes.find(key)
        return f"/repos/{path}/issues/{number}"

    def _ticket(self, project: str, raw: dict) -> Ticket:
        labels = frozenset(label["name"] for label in raw["labels"])
        links = raw.get("issue_dependencies_summary") or {}
        mark = f"{links.get('blocked_by')} {links.get('total_blocked_by')} {raw.get('updated_at')}"
        return Ticket(
            key=f"{project}-{raw['number']}",
            repos=self.homes.repos(project),
            labels=labels,
            closed=raw["state"] == "closed",
            merged=False,
            assignee=raw["assignees"][0]["login"] if raw["assignees"] else None,
            text=f"{raw['title']}\n{raw['body'] or ''}",
            url=raw.get("html_url", ""),
            title=raw["title"],
            status=raw["state"].capitalize(),
            created=timestamp(raw["created_at"]) if raw.get("created_at") else 0,
            link_mark=mark if links.get("blocked_by") else "",
        )

    def ready(self, label: str = READY) -> list[Ticket]:
        return [
            self._ticket(project, raw)
            for project, path in self.homes.paths.items()
            for raw in self.api.pages(f"/repos/{path}/issues", labels=label, state="open")
            if "pull_request" not in raw
        ]

    def completed(self, label: str, user: str, every: bool) -> list[Ticket]:
        asked = {"labels": label, "assignee": user, "state": "all", "sort": "updated", "direction": "desc"}
        return [
            self._ticket(project, raw)
            for project, path in self.homes.paths.items()
            for raw in self.api.pages(f"/repos/{path}/issues", every, **asked)
            if "pull_request" not in raw
        ]

    def search(self, projects: list[str], words: list[str]) -> list[Ticket]:
        held = " ".join(f"repo:{self.homes.paths[p]}" for p in projects if p in self.homes.paths)
        if not held:
            return []
        said = " OR ".join(f'"{word}"' for word in words)
        page = self.api.call("GET", "/search/issues", q=f"{held} is:issue is:open {said}", per_page=PAGE)
        found = []
        for raw in page["items"]:
            path = raw["repository_url"].partition("/repos/")[2]
            if key := self.homes.key_of(path, raw["number"]):
                found.append(self._ticket(key.rpartition("-")[0], raw))
        return found

    def get(self, key: str) -> Ticket:
        try:
            return self._ticket(key.rsplit("-", 1)[0], self.api.call("GET", self._path(key)))
        except NotFound as e:
            raise TicketGone(key) from e

    def blockers(self, ticket: Ticket, fresh: bool = False) -> list[str]:
        """The issue's own count says whether to ask, and it comes with the ticket, so no kept answer is stale."""
        if not ticket.link_mark:
            return []
        kept = self.links.get(ticket.key)
        if kept and kept[0] == ticket.link_mark:
            return kept[1]
        try:
            listed = self.api.pages(f"{self._path(ticket.key)}/dependencies/blocked_by")
        except NotFound:
            return []
        found = [self._name(raw) for raw in listed if raw["state"] == "open"]
        found = found or ["an issue this account can't see"]
        self.links[ticket.key] = (ticket.link_mark, found)
        return found

    def _name(self, raw: dict) -> str:
        path = raw["repository_url"].split("/repos/", 1)[-1]
        return self.homes.key_of(path, raw["number"]) or f"{path}#{raw['number']}"

    def budget(self) -> Budget:
        return self.api.budget

    def updated(self, keys: Sequence[str]) -> dict[str, str]:
        wanted: dict[str, dict[int, str]] = {}
        for key in keys:
            path, number = self.homes.find(key)
            wanted.setdefault(path, {})[int(number)] = key
        found = {}
        for path, numbers in wanted.items():
            recent = self.api.call(
                "GET", f"/repos/{path}/issues", state="all", sort="updated", direction="desc", per_page=RECENT
            )
            for raw in recent:
                if raw["number"] in numbers:
                    found[numbers[raw["number"]]] = f"{raw['updated_at']} {raw.get('comments', '')}"
        return found

    def create(self, project: str, title: str, body: str) -> str:
        project, path = self.homes.home_of(project)
        made = self.api.call("POST", f"/repos/{path}/issues", {"title": title, "body": body})
        return f"{project}-{made['number']}"

    def link(self, key: str, blocker: str) -> None:
        try:
            known = self.api.call("GET", self._path(blocker))["id"]
            self.api.call("POST", f"{self._path(key)}/dependencies/blocked_by", {"issue_id": known})
        except NotFound as e:
            raise ServiceError("GitHub has no issue dependencies here", service=self.name) from e

    def add_label(self, key: str, label: str) -> None:
        self.api.call("POST", f"{self._path(key)}/labels", {"labels": [label]})

    def remove_label(self, key: str, label: str) -> None:
        if label in self.get(key).labels:
            self.api.call("DELETE", f"{self._path(key)}/labels/{urllib.parse.quote(label, safe='')}")

    def assign(self, key: str, user: str) -> None:
        self.api.call("POST", f"{self._path(key)}/assignees", {"assignees": [user]})

    def comment(self, key: str, text: str) -> None:
        self.api.call("POST", f"{self._path(key)}/comments", {"body": text})

    def comments(self, key: str) -> list[dict]:
        found = oldest_first(self.api.pages(f"{self._path(key)}/comments"))
        return [_comment("issue", c, c["created_at"]) for c in found]


def _comment(kind: str, raw: dict, at: str) -> dict:
    found = {
        "id": f"{kind}-{raw['id']}",
        "at": timestamp(at),
        "author": raw["user"]["login"],
        "text": raw["body"] or "",
    }
    return {**found, "bot": "GitHub"} if raw["user"].get("type") == "Bot" else found


def _check(run: dict) -> Result:
    started = timestamp(run["started_at"]) if run["started_at"] else None
    if run["status"] != "completed":
        return Result(run["name"], "running" if run["status"] == "in_progress" else "waiting", started)
    ended = "failed" if run["conclusion"] in FAILED else "canceled" if run["conclusion"] == "cancelled" else "passed"
    return Result(run["name"], ended, started, timestamp(run["completed_at"]))


def _status(status: dict) -> Result:
    ended = {"pending": "running", "success": "passed"}.get(status["state"], "failed")
    return Result(status["context"], ended, timestamp(status["created_at"]), timestamp(status["updated_at"]))


def _progress(job: dict) -> JobProgress:
    steps = job.get("steps") or []
    open_steps = [(n, s) for n, s in enumerate(steps, 1) if s["status"] != "completed"]
    now = next((one for one in open_steps if one[1]["status"] == "in_progress"), open_steps[0] if open_steps else None)
    at, step = (now[0], now[1]["name"]) if now else (len(steps), steps[-1]["name"] if steps else "")
    return JobProgress(job["name"], at, len(steps), step)


def _pull(repo: str, raw: dict) -> MergeRequest:
    return MergeRequest(
        repo,
        raw["number"],
        "merged" if raw["merged_at"] else raw["state"],
        raw["head"]["sha"],
        url=raw.get("html_url", ""),
        branch=raw["head"]["ref"],
        base=raw.get("base", {}).get("ref", ""),
        merge_sha=(raw.get("merge_commit_sha") or "") if raw["merged_at"] else "",
    )


class GitHubCode(Branches):
    name = "GitHub"

    @classmethod
    def connect(cls, settings: dict, code: dict) -> "GitHubCode":
        return cls(connection(settings), settings["projects"])

    def has_user(self, name: str) -> bool:
        return _has_user(self.api, name)

    def whoami(self) -> str:
        return _whoami(self.api)

    def may_open_mrs(self, repo: str) -> bool:
        return self.api.call("GET", f"/repos/{self.projects[repo]}").get("has_pull_requests") is not False

    def problems(self) -> Iterator[Issue]:
        yield from ask(self.api, "/user", {f"repo {path}": f"/repos/{path}" for path in self.projects.values()})

    def __init__(self, api: Rest, projects: dict[str, str]):
        self.api = api
        self.projects = projects

    def repos_in(self, where: str) -> list[tuple[str, bool]]:
        if "/" not in where:
            return [(raw["full_name"], bool(raw.get("archived"))) for raw in self._owned(where)]
        raw = self.api.call("GET", f"/repos/{where}")
        home = (raw["full_name"], bool(raw.get("archived")))
        try:
            held = self.api.call("GET", f"/repos/{where}/contents/.gitmodules")
        except NotFound:
            return [home]
        host = (urllib.parse.urlsplit(self.api.url).hostname or "").removeprefix("api.")
        return [home, *submodules(base64.b64decode(held["content"]).decode(errors="replace"), home[0], host)]

    def _owned(self, name: str) -> list[dict]:
        """An organization's repos, or a person's. Only your own list has your private ones."""
        try:
            return self.api.pages(f"/orgs/{name}/repos")
        except NotFound:
            if self.api.call("GET", "/user")["login"].lower() == name.lower():
                return self.api.pages("/user/repos", affiliation="owner")
            return self.api.pages(f"/users/{name}/repos")

    def budget(self) -> Budget:
        return self.api.budget

    def updated(self, mrs: Sequence[MergeRequest]) -> dict[str, str]:
        found = {}
        for repo, mine in by_repo(mrs).items():
            path = f"/repos/{self.projects[repo]}"
            recent = self.api.call(
                "GET", f"{path}/pulls", state="all", sort="updated", direction="desc", per_page=RECENT
            )
            stamps = {raw["number"]: raw["updated_at"] for raw in recent}
            for mr in mine:
                done = self._finished(f"{path}/commits/{mr.sha}") if mr.state == "open" else ""
                if mr.number in stamps or mr.state == "open":
                    found[str(mr)] = f"{stamps.get(mr.number, '')} {done}"
        return found

    def _finished(self, commit: str) -> str:
        """Which of the commit's checks have ended, and how."""
        runs = [_check(run) for run in self._all(f"{commit}/check-runs", "check_runs")]
        results = runs + [_status(s) for s in self._all(f"{commit}/status", "statuses")]
        return ",".join(sorted(f"{r.name}={r.state}@{r.finished}" for r in results if r.finished))

    def mrs_from(self, repo: str, branch: str) -> list[MergeRequest]:
        path = self.projects[repo]
        found = self.api.pages(f"/repos/{path}/pulls", head=f"{path.split('/')[0]}:{branch}", state="all")
        return [_pull(repo, pr) for pr in found if pr["head"]["ref"] == branch]

    def find(self, repo: str, number: int) -> MergeRequest:
        return _pull(repo, self.api.call("GET", f"/repos/{self.projects[repo]}/pulls/{number}"))

    def open_mr(self, repo: str, branch: str, base: str, title: str, text: str, draft: bool = False) -> MergeRequest:
        return _pull(
            repo,
            self.api.call(
                "POST",
                f"/repos/{self.projects[repo]}/pulls",
                {"title": title, "head": branch, "base": base, "body": text, **({"draft": True} if draft else {})},
            ),
        )

    def mark(self, mr: MergeRequest, status: str, prefix: str = STATUS_PREFIX) -> None:
        labels = f"/repos/{self.projects[mr.repo]}/issues/{mr.number}/labels"
        there = {raw["name"] for raw in self.api.pages(labels)}
        for old in other_statuses(there, status, prefix):
            self.api.call("DELETE", f"{labels}/{urllib.parse.quote(old, safe='')}")
        if status and status not in there:
            self.api.call("POST", labels, {"labels": [status]})

    def description(self, mr: MergeRequest) -> str:
        return self.api.call("GET", f"/repos/{self.projects[mr.repo]}/pulls/{mr.number}").get("body") or ""

    def describe(self, mr: MergeRequest, text: str) -> None:
        self.api.call("PATCH", f"/repos/{self.projects[mr.repo]}/pulls/{mr.number}", {"body": text})

    def reply(self, mr: MergeRequest, text: str, thread: str | None) -> None:
        base = f"/repos/{self.projects[mr.repo]}"
        to = f"pulls/{mr.number}/comments/{thread}/replies" if thread else f"issues/{mr.number}/comments"
        self.api.call("POST", f"{base}/{to}", {"body": text})

    def said(self, mr: MergeRequest) -> list[tuple[str, str]]:
        base = f"/repos/{self.projects[mr.repo]}"
        found = [("", c["body"] or "") for c in self.api.pages(f"{base}/issues/{mr.number}/comments")]
        for c in self.api.pages(f"{base}/pulls/{mr.number}/comments"):
            found.append((f"{c['path']}:{c.get('line') or c.get('original_line')}", c["body"] or ""))
        return found

    def diff(self, mr: MergeRequest) -> dict[str, dict[int, int | None]]:
        files = self.api.pages(f"/repos/{self.projects[mr.repo]}/pulls/{mr.number}/files")
        return {one["filename"]: patch_lines(one.get("patch") or "") for one in files}

    def note_line(self, mr: MergeRequest, text: str, path: str, line: int, old: int | None) -> None:
        self.api.call(
            "POST",
            f"/repos/{self.projects[mr.repo]}/pulls/{mr.number}/comments",
            {"body": text, "commit_id": mr.sha, "path": path, "line": line, "side": "RIGHT"},
        )

    def failed_logs(self, mr: MergeRequest) -> list[tuple[str, str]]:
        """The log of each failed job, or a link where another CI system keeps it."""
        base, found = f"/repos/{self.projects[mr.repo]}", []
        for run in self.api.call("GET", f"{base}/actions/runs", head_sha=mr.sha, per_page=PAGE)["workflow_runs"]:
            for job in self._all(f"{base}/actions/runs/{run['id']}/jobs", "jobs"):
                if job["conclusion"] in FAILED:
                    found.append((job["name"], self.api.text(f"{base}/actions/jobs/{job['id']}/logs")))
        return found + [
            (s["context"], f"{s.get('description') or ''}\n{s.get('target_url') or ''}".strip())
            for s in self._all(f"{base}/commits/{mr.sha}/status", "statuses")
            if _status(s).state == "failed"
        ]

    def branches(self, repo: str, prefix: str) -> list[Branch]:
        found = self.api.pages(f"/repos/{self.projects[repo]}/git/matching-refs/heads/{prefix}")
        names = [ref["ref"].removeprefix("refs/heads/") for ref in found]
        site = self.api.url.replace("://api.github.com", "://github.com").removesuffix("/api/v3")
        return [Branch(repo, name, f"{site}/{self.projects[repo]}/tree/{name}") for name in names]

    def _create_branch(self, repo: str, name: str, source: str) -> None:
        base = f"/repos/{self.projects[repo]}/git"
        sha = self.api.call("GET", f"{base}/ref/heads/{source}")["object"]["sha"]
        self.api.call("POST", f"{base}/refs", {"ref": f"refs/heads/{name}", "sha": sha})

    def _remove_branch(self, repo: str, name: str) -> None:
        self.api.call("DELETE", f"/repos/{self.projects[repo]}/git/refs/heads/{name}")

    def activity(self, mr: MergeRequest, since: float) -> list[dict]:
        base = f"/repos/{self.projects[mr.repo]}"
        pull = f"{base}/pulls/{mr.number}"
        talk = self.api.pages(f"{base}/issues/{mr.number}/comments")
        found = [(c, _comment("issue", c, c["created_at"])) for c in talk]
        for c in self.api.pages(f"{pull}/comments"):
            line = c.get("line") or c.get("original_line")
            found.append((
                c,
                {
                    **_comment("inline", c, c["created_at"]),
                    "where": f"{c['path']}:{line}",
                    "thread": str(c.get("in_reply_to_id") or c["id"]),
                },
            ))
        for r in self.api.pages(f"{pull}/reviews"):
            text = r["body"] or ""
            if r["state"] == "CHANGES_REQUESTED":
                text = f"Requested changes. {text}".strip()
            if text and r.get("submitted_at"):
                found.append((r, {**_comment("review", r, r["submitted_at"]), "text": text}))
        return [
            {**e, "reviewer": raw.get("author_association") in TEAM}
            for raw, e in found
            if raw["user"].get("type") != "Bot"
        ]

    def default_branch(self, repo: str) -> str:
        return self.api.call("GET", f"/repos/{self.projects[repo]}")["default_branch"]

    def head(self, repo: str) -> str:
        """The newest commit on the default branch."""
        return self.api.call("GET", f"/repos/{self.projects[repo]}/commits", per_page=1)[0]["sha"]

    def conflict(self, mr: MergeRequest) -> bool | None:
        """None while GitHub is still working it out."""
        pull = self.api.call("GET", f"/repos/{self.projects[mr.repo]}/pulls/{mr.number}")
        return None if pull["mergeable"] is None else pull["mergeable_state"] == "dirty"

    def _all(self, path: str, name: str, **params: Any) -> list[dict]:
        """Every page of an answer that holds its list under a name."""
        found: list[dict] = []
        page = 1
        while True:
            batch = self.api.call("GET", path, per_page=PAGE, page=page, **params)[name]
            found += batch
            if len(batch) < PAGE:
                return found
            page += 1

    def ci_files(self, mr: MergeRequest) -> bool:
        base = f"/repos/{self.projects[mr.repo]}"
        target = self.api.call("GET", f"{base}/pulls/{mr.number}")["base"]["ref"]

        def listing(ref: str, folder: str) -> list[str]:
            try:
                return [one["path"] for one in self.api.call("GET", f"{base}/contents/{folder}".rstrip("/"), ref=ref)]
            except NotFound:
                return []

        return any(listed_ci(partial(listing, ref)) for ref in (target, mr.sha))

    def ci(self, mr: MergeRequest) -> CI | None:
        """The commit's check runs, and the commit statuses other CI systems post, as one run."""
        commit = f"/repos/{self.projects[mr.repo]}/commits/{mr.sha}"
        runs = [_check(run) for run in self._all(f"{commit}/check-runs", "check_runs")]
        return one_run(mr.sha, runs + [_status(s) for s in self._all(f"{commit}/status", "statuses")])

    def progress(self, mr: MergeRequest) -> list[JobProgress]:
        """The GitHub Actions jobs in progress on the commit. Other CI systems post no steps."""
        base = f"/repos/{self.projects[mr.repo]}/actions/runs"
        return [
            _progress(job)
            for run in self._all(base, "workflow_runs", head_sha=mr.sha)
            if run["status"] != "completed"
            for job in self._all(f"{base}/{run['id']}/jobs", "jobs")
            if job["status"] == "in_progress"
        ]
