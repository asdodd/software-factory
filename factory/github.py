"""GitHub issues as tickets, GitHub pull requests as MRs.

Issue 12 of the issues repo is ticket <project>-12. A ticket's repos are its
`repo:<name>` labels, or default_repos when it has none.
"""

import urllib.parse

from factory.remote import HostedTracker, MergeRequest, NotFound, Rest, timestamp
from factory.tracker import READY, STATUS_PREFIX, Ticket, TicketGone

REPO_LABEL = "repo:"


class GitHubIssues:
    def __init__(self, api: Rest, repo: str, project: str, default_repos: list[str]):
        self.api = api
        self.base = f"/repos/{repo}/issues"
        self.project = project
        self.default_repos = tuple(default_repos)

    def _path(self, key: str) -> str:
        return f"{self.base}/{int(key.rsplit('-', 1)[1])}"

    def _ticket(self, raw: dict) -> Ticket:
        labels = frozenset(label["name"] for label in raw["labels"])
        named = tuple(sorted(x.removeprefix(REPO_LABEL) for x in labels if x.startswith(REPO_LABEL)))
        return Ticket(key=f"{self.project}-{raw['number']}", repos=named or self.default_repos, labels=labels,
                      closed=raw["state"] == "closed", merged=False,
                      assignee=raw["assignees"][0]["login"] if raw["assignees"] else None)

    def ready(self) -> list[Ticket]:
        found = self.api.pages(self.base, labels=READY, state="open")
        return [self._ticket(raw) for raw in found if "pull_request" not in raw]

    def get(self, key: str) -> Ticket:
        try:
            return self._ticket(self.api.call("GET", self._path(key)))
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


class GitHubCode:
    def __init__(self, api: Rest, projects: dict[str, str]):
        self.api = api
        self.projects = projects

    def mrs_from(self, repo: str, branch: str) -> list[MergeRequest]:
        path = self.projects[repo]
        found = self.api.pages(f"/repos/{path}/pulls", head=f"{path.split('/')[0]}:{branch}", state="all")
        return [MergeRequest(repo, pr["number"], "merged" if pr["merged_at"] else pr["state"], pr["head"]["sha"],
                             timestamp(pr["merged_at"]) if pr["merged_at"] else None)
                for pr in found if pr["head"]["ref"] == branch]

    def branches(self, repo: str, prefix: str) -> list[str]:
        found = self.api.pages(f"/repos/{self.projects[repo]}/git/matching-refs/heads/{prefix}")
        return [ref["ref"].removeprefix("refs/heads/") for ref in found]

    def activity(self, mr: MergeRequest) -> list[dict]:
        base = f"/repos/{self.projects[mr.repo]}"
        pull = f"{base}/pulls/{mr.number}"
        talk = [_comment("issue", c, c["created_at"])
                for c in self.api.pages(f"{base}/issues/{mr.number}/comments")]
        talk += [_comment("inline", c, c["created_at"]) for c in self.api.pages(f"{pull}/comments")]
        talk += [_comment("review", r, r["submitted_at"]) for r in self.api.pages(f"{pull}/reviews") if r["body"]]
        return [{"kind": "mr_comment", **e} for e in talk] + self._checks(base, mr)

    def _checks(self, base: str, mr: MergeRequest) -> list[dict]:
        runs = self.api.call("GET", f"{base}/commits/{mr.sha}/check-runs", per_page=100)["check_runs"]
        if not runs or any(r["status"] != "completed" for r in runs):
            return []
        failed = sorted(r["name"] for r in runs if r["conclusion"] in ("failure", "timed_out", "startup_failure"))
        verdict = f"failed: {', '.join(failed)}" if failed else "passed"
        return [{"id": f"checks-{mr.sha}-{verdict}", "kind": "pipeline", "author": "github",
                 "at": max(timestamp(r["completed_at"]) for r in runs),
                 "text": f"{mr.repo} MR {mr.number} checks {verdict}"}]


def github_tracker(cfg: dict) -> HostedTracker:
    api = Rest(cfg.get("url", "https://api.github.com"), cfg.get("token_env", "GITHUB_TOKEN"))
    issues = GitHubIssues(api, cfg["issues"], cfg.get("project", "GH"), cfg.get("default_repos", []))
    return HostedTracker(issues, GitHubCode(api, cfg["projects"]))
