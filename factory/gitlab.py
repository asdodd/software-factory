"""GitLab issues as tickets, and GitLab branches and merge requests (REST v4)."""

import time
import urllib.parse
from collections.abc import Iterator, Sequence
from functools import partial
from typing import Any

from factory.ci import listed_ci
from factory.remote import (
    RECENT,
    Branches,
    Homes,
    Issue,
    NotFound,
    Rest,
    ask,
    by_repo,
    oldest_first,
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

STATES = {"opened": "open", "locked": "open", "merged": "merged", "closed": "closed"}
PASSED = ("success", "skipped", "manual")
QUEUED = ("created", "waiting_for_resource", "preparing", "pending", "waiting_for_callback", "scheduled")
UNSETTLED = ("unchecked", "checking", "cannot_be_merged_recheck")
BOT_RETRY_SECONDS = 3600
DEVELOPER = 30
LINKS_SECONDS = 600
ASKED = "requested changes"


def connection(settings: dict) -> Rest:
    return Rest(settings["url"], settings.get("token_env", "GITLAB_TOKEN"), "PRIVATE-TOKEN", "", name="GitLab")


def _project(path: str) -> str:
    return f"/api/v4/projects/{urllib.parse.quote(path, safe='')}"


def _whoami(api: Rest) -> str:
    user = api.call("GET", "/api/v4/user")
    return "" if user.get("bot") else user["username"]


BOTS: dict[tuple[str, int], tuple[bool, float]] = {}
"""(whether an account is a bot, until when that holds). A note's author doesn't say."""


def _marked(api: Rest, author: dict) -> dict:
    """What to add to a comment of this author."""
    if "id" not in author:
        return {}
    key = (api.url, author["id"])
    bot, until = BOTS.get(key, (False, 0.0))
    if time.monotonic() >= until:
        try:
            bot = api.call("GET", f"/api/v4/users/{author['id']}").get("bot") is True
            until = float("inf")
        except (ServiceError, NotFound):
            bot, until = False, time.monotonic() + BOT_RETRY_SECONDS
        BOTS[key] = bot, until
    return {"bot": "GitLab"} if bot else {}


def _has_user(api: Rest, name: str) -> bool:
    return bool(api.call("GET", "/api/v4/users", username=name))


class GitLabIssues:
    name = "GitLab"

    @classmethod
    def connect(cls, settings: dict, code: dict) -> "GitLabIssues":
        return cls(connection(settings), Homes.from_settings(settings, code, "GL"))

    def __init__(self, api: Rest, homes: Homes):
        self.api = api
        self.homes = homes
        self.links: dict[str, tuple[str, float, list[str]]] = {}

    def has_user(self, name: str) -> bool:
        return _has_user(self.api, name)

    def whoami(self) -> str:
        return _whoami(self.api)

    def my_projects(self) -> list[str]:
        return []

    def problems(self, projects: list[str]) -> Iterator[Issue]:
        yield from self.homes.problems(projects)
        yield from self.homes.shown(self.api, "/api/v4/user", _project)

    def _issue(self, key: str) -> str:
        path, number = self.homes.find(key)
        return f"{_project(path)}/issues/{number}"

    def _call(self, method: str, key: str, suffix: str = "", body: dict | None = None) -> dict:
        try:
            return self.api.call(method, self._issue(key) + suffix, body)
        except NotFound as e:
            raise TicketGone(key) from e

    def _ticket(self, project: str, raw: dict) -> Ticket:
        labels = frozenset(raw["labels"])
        return Ticket(
            key=f"{project}-{raw['iid']}",
            repos=self.homes.repos(project),
            labels=labels,
            closed=raw["state"] == "closed",
            merged=False,
            assignee=raw["assignees"][0]["username"] if raw["assignees"] else None,
            text=f"{raw['title']}\n{raw['description'] or ''}",
            url=raw["web_url"],
            title=raw["title"],
            status="Closed" if raw["state"] == "closed" else "Open",
            created=timestamp(raw["created_at"]),
            link_mark=raw.get("updated_at") or raw["created_at"],
        )

    def ready(self, label: str = READY) -> list[Ticket]:
        return [
            self._ticket(project, raw)
            for project, path in self.homes.paths.items()
            for raw in self.api.pages(f"{_project(path)}/issues", labels=label, state="opened")
        ]

    def completed(self, label: str, user: str, every: bool) -> list[Ticket]:
        asked = {"labels": label, "assignee_username": user, "order_by": "updated_at", "sort": "desc"}
        return [
            self._ticket(project, raw)
            for project, path in self.homes.paths.items()
            for raw in self.api.pages(f"{_project(path)}/issues", every, **asked)
        ]

    def search(self, projects: list[str], words: list[str]) -> list[Ticket]:
        """A request a word, because GitLab wants every word of one search. It asks one project, or the group that
        holds them all, or everything the token sees."""
        paths = {self.homes.paths[p].lower(): p for p in projects if p in self.homes.paths}
        if not paths:
            return []
        groups = {path.rpartition("/")[0] for path in paths}
        asked: dict[str, Any] = {}
        if len(paths) == 1:
            where = f"{_project(next(iter(paths)))}/issues"
        elif len(groups) == 1:
            where = f"/api/v4/groups/{urllib.parse.quote(groups.pop(), safe='')}/issues"
        else:
            where, asked = "/api/v4/issues", {"scope": "all"}
        found: dict[str, Ticket] = {}
        for word in words:
            try:
                listed = self.api.call("GET", where, state="opened", search=word, per_page=100, **asked)
            except NotFound as e:
                raise ServiceError(e.short, str(e), self.name) from e
            for raw in listed:
                path = raw["references"]["full"].rpartition("#")[0].lower()
                if path in paths:
                    ticket = self._ticket(paths[path], raw)
                    found[ticket.key] = ticket
        return list(found.values())

    def get(self, key: str) -> Ticket:
        return self._ticket(key.rsplit("-", 1)[0], self._call("GET", key))

    def blockers(self, ticket: Ticket, fresh: bool = False) -> list[str]:
        """An issue doesn't say whether it has links, so each is asked about once, and again when it changes. A
        blocker that closes changes nothing on the issue it blocked, so a blocked one is asked about every
        LINKS_SECONDS too."""
        kept = self.links.get(ticket.key)
        if (
            kept
            and not fresh
            and kept[0] == ticket.link_mark
            and (not kept[2] or time.monotonic() - kept[1] < LINKS_SECONDS)
        ):
            return kept[2]
        try:
            listed = self.api.pages(f"{self._issue(ticket.key)}/links")
        except NotFound:
            listed = []
        found = [
            self._name(raw) for raw in listed if raw.get("link_type") == "is_blocked_by" and raw["state"] == "opened"
        ]
        self.links[ticket.key] = (ticket.link_mark, time.monotonic(), found)
        return found

    def _name(self, raw: dict) -> str:
        full = (raw.get("references") or {}).get("full", "")
        path = full.rpartition("#")[0]
        return self.homes.key_of(path, raw["iid"]) or full or f"issue {raw['iid']} of another project"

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
                "GET", f"{_project(path)}/issues", order_by="updated_at", sort="desc", per_page=RECENT
            )
            for raw in recent:
                if raw["iid"] in numbers:
                    found[numbers[raw["iid"]]] = f"{raw['updated_at']} {raw.get('user_notes_count', '')}"
        return found

    def create(self, project: str, title: str, body: str) -> str:
        project, path = self.homes.home_of(project)
        made = self.api.call("POST", f"{_project(path)}/issues", {"title": title, "description": body})
        return f"{project}-{made['iid']}"

    def link(self, key: str, blocker: str) -> None:
        """Only some tiers have this kind of link."""
        path, number = self.homes.find(blocker)
        asked = {"target_project_id": path, "target_issue_iid": number, "link_type": "is_blocked_by"}
        try:
            self._call("POST", key, "/links", asked)
        except TicketGone as e:
            raise ServiceError("GitLab has no such links here", service=self.name) from e

    def add_label(self, key: str, label: str) -> None:
        self._call("PUT", key, body={"add_labels": label})

    def remove_label(self, key: str, label: str) -> None:
        self._call("PUT", key, body={"remove_labels": label})

    def assign(self, key: str, user: str) -> None:
        found = self.api.call("GET", "/api/v4/users", username=user)
        if not found:
            raise ServiceError(f"GitLab has no user {user}", service=self.name)
        self._call("PUT", key, body={"assignee_ids": [found[0]["id"]]})

    def comment(self, key: str, text: str) -> None:
        self._call("POST", key, "/notes", {"body": text})

    def comments(self, key: str) -> list[dict]:
        return [
            {
                "id": f"note-{n['id']}",
                "at": timestamp(n["created_at"]),
                "author": n["author"]["username"],
                "text": n["body"],
                **_marked(self.api, n["author"]),
            }
            for n in oldest_first(self.api.pages(f"{self._issue(key)}/notes", sort="asc", order_by="created_at"))
            if not n["system"]
        ]


def _merge_request(repo: str, raw: dict) -> MergeRequest:
    conflict = None if raw.get("merge_status") in UNSETTLED else raw.get("has_conflicts", False)
    merged = raw.get("merge_commit_sha") or raw.get("squash_commit_sha") or raw["sha"]
    return MergeRequest(
        repo,
        raw["iid"],
        STATES[raw["state"]],
        raw["sha"],
        conflict,
        raw.get("web_url", ""),
        raw["source_branch"],
        raw.get("target_branch", ""),
        merged if STATES[raw["state"]] == "merged" else "",
    )


class GitLabCode(Branches):
    name = "GitLab"

    @classmethod
    def connect(cls, settings: dict, code: dict) -> "GitLabCode":
        return cls(connection(settings), settings["projects"])

    def has_user(self, name: str) -> bool:
        return _has_user(self.api, name)

    def whoami(self) -> str:
        return _whoami(self.api)

    def may_open_mrs(self, repo: str) -> bool:
        raw = self.api.call("GET", self._base(repo))
        if raw.get("merge_requests_access_level") == "disabled":
            return False
        held = [one for one in (raw.get("permissions") or {}).values() if one]
        return not held or max(one["access_level"] for one in held) >= DEVELOPER

    def problems(self) -> Iterator[Issue]:
        yield from ask(
            self.api, "/api/v4/user", {f"repo {self.projects[name]}": self._base(name) for name in self.projects}
        )

    def __init__(self, api: Rest, projects: dict[str, str]):
        self.api = api
        self.projects = projects
        self.developers: dict[str, set[str]] = {}

    def _base(self, repo: str) -> str:
        return _project(self.projects[repo])

    def repos_in(self, where: str) -> list[tuple[str, bool]]:
        try:
            group = f"/api/v4/groups/{urllib.parse.quote(where, safe='')}/projects"
            listed = self.api.pages(group, include_subgroups="true", with_shared="false")
            return [(raw["path_with_namespace"], bool(raw.get("archived"))) for raw in listed]
        except NotFound:
            if "/" not in where:
                listed = self.api.pages(f"/api/v4/users/{urllib.parse.quote(where, safe='')}/projects")
                return [(raw["path_with_namespace"], bool(raw.get("archived"))) for raw in listed]
            raw = self.api.call("GET", _project(where))
        home = (raw["path_with_namespace"], bool(raw.get("archived")))
        try:
            modules = self.api.text(f"{_project(where)}/repository/files/.gitmodules/raw?ref=HEAD")
        except NotFound:
            return [home]
        return [home, *submodules(modules, home[0], urllib.parse.urlsplit(self.api.url).hostname or "")]

    def budget(self) -> Budget:
        return self.api.budget

    def updated(self, mrs: Sequence[MergeRequest]) -> dict[str, str]:
        found = {}
        for repo, mine in by_repo(mrs).items():
            newest: dict[str, Any] = {"order_by": "updated_at", "sort": "desc", "per_page": RECENT}
            recent = self.api.call("GET", f"{self._base(repo)}/merge_requests", state="all", **newest)
            raws = {raw["iid"]: raw for raw in recent}
            runs = self.api.call("GET", f"{self._base(repo)}/pipelines", **newest)
            for mr in mine:
                if mr.number not in raws and mr.state != "open":
                    continue
                raw, merged = raws.get(mr.number, {}), f"refs/merge-requests/{mr.number}/"
                done = sorted(
                    f"{run['id']}={run['status']}"
                    for run in runs
                    if (run["sha"] == mr.sha or run["ref"].startswith(merged))
                    and run["status"] in (*PASSED, "failed", "canceled")
                )
                said = (raw.get("updated_at", ""), raw.get("user_notes_count", ""), raw.get("merge_status", ""))
                found[str(mr)] = f"{' '.join(map(str, said))} {','.join(done)}"
        return found

    def mrs_from(self, repo: str, branch: str) -> list[MergeRequest]:
        found = self.api.pages(
            f"{self._base(repo)}/merge_requests", source_branch=branch, state="all", with_merge_status_recheck="true"
        )
        return [_merge_request(repo, mr) for mr in found]

    def find(self, repo: str, number: int) -> MergeRequest:
        return _merge_request(repo, self.api.call("GET", f"{self._base(repo)}/merge_requests/{number}"))

    def open_mr(self, repo: str, branch: str, base: str, title: str, text: str, draft: bool = False) -> MergeRequest:
        return _merge_request(
            repo,
            self.api.call(
                "POST",
                f"{self._base(repo)}/merge_requests",
                {
                    "source_branch": branch,
                    "target_branch": base,
                    "title": f"Draft: {title}" if draft else title,
                    "description": text,
                },
            ),
        )

    def mark(self, mr: MergeRequest, status: str, prefix: str = STATUS_PREFIX) -> None:
        """Take off any other status too: GitLab does that by itself only on some tiers."""
        path = f"{self._base(mr.repo)}/merge_requests/{mr.number}"
        there = set(self.api.call("GET", path)["labels"])
        change = {"remove_labels": ",".join(other_statuses(there, status, prefix))}
        change["add_labels"] = status if status not in there else ""
        if any(change.values()):
            self.api.call("PUT", path, {name: value for name, value in change.items() if value})

    def description(self, mr: MergeRequest) -> str:
        return self.api.call("GET", f"{self._base(mr.repo)}/merge_requests/{mr.number}").get("description") or ""

    def describe(self, mr: MergeRequest, text: str) -> None:
        self.api.call("PUT", f"{self._base(mr.repo)}/merge_requests/{mr.number}", {"description": text})

    def reply(self, mr: MergeRequest, text: str, thread: str | None) -> None:
        to = f"discussions/{thread}/notes" if thread else "notes"
        self.api.call("POST", f"{self._base(mr.repo)}/merge_requests/{mr.number}/{to}", {"body": text})

    def said(self, mr: MergeRequest) -> list[tuple[str, str]]:
        found = []
        for thread in self.api.pages(f"{self._base(mr.repo)}/merge_requests/{mr.number}/discussions"):
            for n in thread["notes"]:
                spot = n.get("position") or {}
                path = spot.get("new_path")
                found.append((f"{path}:{spot.get('new_line')}" if path else "", n["body"]))
        return found

    def _diffs(self, mr: MergeRequest) -> list[dict]:
        return self.api.pages(f"{self._base(mr.repo)}/merge_requests/{mr.number}/diffs")

    def diff(self, mr: MergeRequest) -> dict[str, dict[int, int | None]]:
        return {one["new_path"]: patch_lines(one.get("diff") or "") for one in self._diffs(mr)}

    def note_line(self, mr: MergeRequest, text: str, path: str, line: int, old: int | None) -> None:
        base = f"{self._base(mr.repo)}/merge_requests/{mr.number}"
        refs = self.api.call("GET", base)["diff_refs"]
        before = next((one["old_path"] for one in self._diffs(mr) if one["new_path"] == path), path)
        position = {**refs, "position_type": "text", "new_path": path, "old_path": before, "new_line": line}
        if old is not None:
            position["old_line"] = old
        self.api.call("POST", f"{base}/discussions", {"body": text, "position": position})

    def failed_logs(self, mr: MergeRequest) -> list[tuple[str, str]]:
        base = self._base(mr.repo)
        run = self.api.call("GET", f"{base}/merge_requests/{mr.number}").get("head_pipeline")
        jobs = self.api.pages(f"{base}/pipelines/{run['id']}/jobs", scope="failed") if run else []
        return [(job["name"], self.api.text(f"{base}/jobs/{job['id']}/trace")) for job in jobs]

    def branches(self, repo: str, prefix: str) -> list[Branch]:
        found = self.api.pages(f"{self._base(repo)}/repository/branches", search=f"^{prefix}")
        return [Branch(repo, b["name"], b.get("web_url", "")) for b in found]

    def _create_branch(self, repo: str, name: str, source: str) -> None:
        self.api.call("POST", f"{self._base(repo)}/repository/branches", branch=name, ref=source)

    def _remove_branch(self, repo: str, name: str) -> None:
        self.api.call("DELETE", f"{self._base(repo)}/repository/branches/{urllib.parse.quote(name, safe='')}")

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
                event = {
                    "id": f"note-{n['id']}",
                    "at": at,
                    "author": n["author"]["username"],
                    "text": n["body"],
                    "thread": thread["id"],
                    "reviewer": self._can_push(mr.repo, n["author"]["username"]),
                    **_marked(self.api, n["author"]),
                }
                path = spot.get("new_path") or spot.get("old_path")
                if path:
                    event["where"] = f"{path}:{spot.get('new_line') or spot.get('old_line')}"
                found.append(event)
        return found

    def default_branch(self, repo: str) -> str:
        return self.api.call("GET", self._base(repo))["default_branch"]

    def head(self, repo: str) -> str:
        """The newest commit on the default branch."""
        return self.api.call("GET", f"{self._base(repo)}/repository/commits", per_page=1)[0]["id"]

    def conflict(self, mr: MergeRequest) -> bool | None:
        """None while GitLab is still working it out."""
        return mr.conflict

    def _pipeline(self, mr: MergeRequest) -> dict | None:
        """The MR's newest pipeline. One for an older commit doesn't count; a merged-results one has its own commit."""
        run = self.api.call("GET", f"{self._base(mr.repo)}/merge_requests/{mr.number}").get("head_pipeline")
        if not run or (run["sha"] != mr.sha and not run["ref"].startswith("refs/merge-requests/")):
            return None
        return run

    def progress(self, mr: MergeRequest) -> list[JobProgress]:
        run = self._pipeline(mr)
        if not run:
            return []
        jobs = self.api.pages(f"{self._base(mr.repo)}/pipelines/{run['id']}/jobs")
        return [
            JobProgress(job["name"], at, len(jobs))
            for at, job in enumerate(sorted(jobs, key=lambda j: j["id"]), 1)
            if job["status"] == "running"
        ]

    def ci_files(self, mr: MergeRequest) -> bool | None:
        """None when the project reads its CI from somewhere else."""
        base = self._base(mr.repo)
        if self.api.call("GET", base).get("ci_config_path"):
            return None
        target = self.api.call("GET", f"{base}/merge_requests/{mr.number}")["target_branch"]

        def listing(ref: str, folder: str) -> list[str]:
            try:
                return [one["path"] for one in self.api.pages(f"{base}/repository/tree", ref=ref, path=folder)]
            except NotFound:
                return []

        return any(listed_ci(partial(listing, ref)) for ref in (target, mr.sha))

    def ci(self, mr: MergeRequest) -> CI | None:
        run = self._pipeline(mr)
        if not run:
            return None
        started = timestamp(run["created_at"])
        status = "passed" if run["status"] in PASSED else run["status"]
        if status not in ("passed", "failed", "canceled"):
            return CI(str(run["id"]), "running", started, queued=run["status"] in QUEUED)
        finished = timestamp(run.get("finished_at") or run["updated_at"])
        return CI(f"{run['id']}-{finished}", status, started, finished, run.get("web_url", ""))
