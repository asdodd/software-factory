"""GitHub issues as tickets, and GitHub pull requests as MRs."""

import time
import urllib.parse
from collections.abc import Iterator

from factory.remote import PAGE, Homes, Issue, NotFound, Rest, ask, timestamp
from factory.tracker import CI, READY, STATUS_PREFIX, Branch, MergeRequest, Ticket, TicketGone

TEAM = ("OWNER", "MEMBER", "COLLABORATOR")
FAILED = ("failure", "timed_out", "startup_failure", "action_required")


def connection(settings: dict) -> Rest:
    return Rest(settings.get("url", "https://api.github.com"), settings.get("token_env", "GITHUB_TOKEN"),
                name="GitHub")


class GitHubIssues:
    name = "GitHub"

    @classmethod
    def connect(cls, settings: dict, code: dict) -> "GitHubIssues":
        return cls(connection(settings), Homes.from_settings(settings, code, "GH"))

    def __init__(self, api: Rest, homes: Homes):
        self.api = api
        self.homes = homes

    def problems(self, projects: list[str]) -> Iterator[Issue]:
        yield from self.homes.problems(projects)
        yield from ask(self.api, "/user", {f"repo {path}": f"/repos/{path}" for path in self.homes.paths.values()})

    def _path(self, key: str) -> str:
        path, number = self.homes.find(key)
        return f"/repos/{path}/issues/{number}"

    def _ticket(self, project: str, raw: dict) -> Ticket:
        labels = frozenset(label["name"] for label in raw["labels"])
        return Ticket(key=f"{project}-{raw['number']}", repos=self.homes.repos(project, labels), labels=labels,
                      closed=raw["state"] == "closed", merged=False,
                      assignee=raw["assignees"][0]["login"] if raw["assignees"] else None,
                      text=f"{raw['title']}\n{raw['body'] or ''}", url=raw.get("html_url", ""),
                      title=raw["title"], status=raw["state"].capitalize(),
                      created=timestamp(raw["created_at"]) if raw.get("created_at") else 0)

    def ready(self) -> list[Ticket]:
        return [self._ticket(project, raw) for project, path in self.homes.paths.items()
                for raw in self.api.pages(f"/repos/{path}/issues", labels=READY, state="open")
                if "pull_request" not in raw]

    def get(self, key: str) -> Ticket:
        try:
            return self._ticket(key.rsplit("-", 1)[0], self.api.call("GET", self._path(key)))
        except NotFound as e:
            raise TicketGone(key) from e

    def add_label(self, key: str, label: str) -> None:
        if label.startswith(STATUS_PREFIX):
            for old in self.get(key).labels:
                if old.startswith(STATUS_PREFIX) and old != label:
                    self.remove_label(key, old)
        self.api.call("POST", f"{self._path(key)}/labels", {"labels": [label]})

    def remove_label(self, key: str, label: str) -> None:
        if label in self.get(key).labels:
            self.api.call("DELETE", f"{self._path(key)}/labels/{urllib.parse.quote(label, safe='')}")

    def assign(self, key: str, user: str) -> None:
        self.api.call("POST", f"{self._path(key)}/assignees", {"assignees": [user]})

    def comment(self, key: str, text: str) -> None:
        self.api.call("POST", f"{self._path(key)}/comments", {"body": text})

    def comments(self, key: str) -> list[dict]:
        return [_comment("issue", c, c["created_at"]) for c in self.api.pages(f"{self._path(key)}/comments")]


def _comment(kind: str, raw: dict, at: str) -> dict:
    return {"id": f"{kind}-{raw['id']}", "at": timestamp(at), "author": raw["user"]["login"], "text": raw["body"] or ""}


def _as_run(status: dict) -> dict:
    """A commit status, in the shape of a check run."""
    return {"name": status["context"], "status": "in_progress" if status["state"] == "pending" else "completed",
            "conclusion": "success" if status["state"] == "success" else "failure",
            "started_at": status["created_at"], "completed_at": status["updated_at"]}


class GitHubCode:
    name = "GitHub"

    @classmethod
    def connect(cls, settings: dict, code: dict) -> "GitHubCode":
        return cls(connection(settings), settings["projects"])

    def problems(self) -> Iterator[Issue]:
        yield from ask(self.api, "/user", {f"repo {path}": f"/repos/{path}" for path in self.projects.values()})

    def __init__(self, api: Rest, projects: dict[str, str]):
        self.api = api
        self.projects = projects

    def mrs_from(self, repo: str, branch: str) -> list[MergeRequest]:
        path = self.projects[repo]
        found = self.api.pages(f"/repos/{path}/pulls", head=f"{path.split('/')[0]}:{branch}", state="all")
        return [MergeRequest(repo, pr["number"], "merged" if pr["merged_at"] else pr["state"], pr["head"]["sha"],
                             url=pr.get("html_url", ""), branch=branch)
                for pr in found if pr["head"]["ref"] == branch]

    def branches(self, repo: str, prefix: str) -> list[Branch]:
        found = self.api.pages(f"/repos/{self.projects[repo]}/git/matching-refs/heads/{prefix}")
        names = [ref["ref"].removeprefix("refs/heads/") for ref in found]
        site = self.api.url.replace("://api.github.com", "://github.com").removesuffix("/api/v3")
        return [Branch(repo, name, f"{site}/{self.projects[repo]}/tree/{name}") for name in names]

    def activity(self, mr: MergeRequest, since: float) -> list[dict]:
        base = f"/repos/{self.projects[mr.repo]}"
        pull = f"{base}/pulls/{mr.number}"
        talk = self.api.pages(f"{base}/issues/{mr.number}/comments")
        found = [(c, _comment("issue", c, c["created_at"])) for c in talk]
        for c in self.api.pages(f"{pull}/comments"):
            line = c.get("line") or c.get("original_line")
            found.append((c, {**_comment("inline", c, c["created_at"]), "where": f"{c['path']}:{line}",
                              "thread": str(c.get("in_reply_to_id") or c["id"])}))
        for r in self.api.pages(f"{pull}/reviews"):
            text = r["body"] or ""
            if r["state"] == "CHANGES_REQUESTED":
                text = f"Requested changes. {text}".strip()
            if text and r.get("submitted_at"):
                found.append((r, {**_comment("review", r, r["submitted_at"]), "text": text}))
        return [{**e, "reviewer": raw.get("author_association") in TEAM} for raw, e in found
                if raw["user"].get("type") != "Bot"]

    def conflict(self, mr: MergeRequest) -> bool | None:
        """None while GitHub is still working it out."""
        pull = self.api.call("GET", f"/repos/{self.projects[mr.repo]}/pulls/{mr.number}")
        return None if pull["mergeable"] is None else pull["mergeable_state"] == "dirty"

    def _all(self, path: str, name: str) -> list[dict]:
        """Every page of an answer that holds its list under a name."""
        found: list[dict] = []
        page = 1
        while True:
            batch = self.api.call("GET", path, per_page=PAGE, page=page)[name]
            found += batch
            if len(batch) < PAGE:
                return found
            page += 1

    def ci(self, mr: MergeRequest) -> CI | None:
        """The commit's check runs, and the commit statuses other CI systems post, as one run."""
        commit = f"/repos/{self.projects[mr.repo]}/commits/{mr.sha}"
        runs = self._all(f"{commit}/check-runs", "check_runs")
        runs += [_as_run(status) for status in self._all(f"{commit}/status", "statuses")]
        if not runs:
            return None
        started = min((timestamp(r["started_at"]) for r in runs if r["started_at"]), default=time.time())
        if any(r["status"] != "completed" for r in runs):
            waiting = all(r["status"] not in ("in_progress", "completed") for r in runs)
            return CI(mr.sha, "running", started, queued=waiting)
        finished = max(timestamp(r["completed_at"]) for r in runs)
        failed = sorted(r["name"] for r in runs if r["conclusion"] in FAILED)
        canceled = any(r["conclusion"] == "cancelled" for r in runs)
        status = "failed" if failed else "canceled" if canceled else "passed"
        return CI(f"{mr.sha}-{finished}", status, started, finished, ", ".join(failed))
