"""How a team uses its ticket tool and its MRs, counted from the latest ones: labels, fields, people and headings.

    python3 -B -m factory.tool survey tickets [<project>]
    python3 -B -m factory.tool survey mrs <repo>

It only reads. A plug-in whose tool the kit doesn't know gives its adapter a `survey(name)` that returns a Survey.
"""

import re
from collections import Counter
from collections.abc import Iterable, Mapping
from contextlib import suppress
from dataclasses import dataclass, field
from typing import Any

from factory import gitlab
from factory.bitbucket import BitbucketCloudCode, BitbucketCode
from factory.github import GitHubCode, GitHubIssues
from factory.gitlab import GitLabCode, GitLabIssues
from factory.jira import JiraIssues
from factory.jira import _project as jira_project
from factory.remote import PAGE, NotFound
from factory.tracker import ServiceError

REVIEWED = 10
MOST_PAGES = 5
MOST, MOST_TITLES, MOST_VALUES = 40, 10, 5
CHARS = 60
HEADING = re.compile(r"^(?:#{1,6}\s+|h[1-6]\.\s*)(.+?)\s*#*$|^\*{1,2}([^*\n]{3,60}?):?\*{1,2}:?\s*$", re.MULTILINE)


@dataclass
class Seen:
    """One ticket or MR. `values` are its other fields that are filled in."""

    title: str
    state: str
    text: str = ""
    labels: list[str] = field(default_factory=list)
    people: list[str] = field(default_factory=list)
    reviewers: list[str] = field(default_factory=list)
    values: dict[str, list[str]] = field(default_factory=dict)


@dataclass
class Survey:
    """`labels` is each label that can be picked, with what the tool says it means."""

    seen: list[Seen]
    labels: dict[str, str] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


def _short(value: object) -> str:
    text = " ".join(str(value).split())
    return text if len(text) <= CHARS else f"{text[: CHARS - 3]}..."


def _said(value: Any) -> list[str]:
    """What a field holds, as a person reads it."""
    if isinstance(value, list):
        return [one for each in value for one in _said(each)]
    if isinstance(value, dict):
        value = next((value[name] for name in ("displayName", "name", "value", "title", "key") if name in value), None)
    return [] if value in (None, "") else [_short(value)]


def _counts(values: Iterable[str], most: int = MOST) -> str:
    counted = Counter(values).most_common()
    more = f", and {len(counted) - most} more" if len(counted) > most else ""
    return ", ".join(f"{name} {count}" for name, count in counted[:most]) + more


def _filled(fields: Mapping[str, Any]) -> dict[str, list[str]]:
    return {name: said for name, value in fields.items() if (said := _said(value))}


def _github_labels(api: Any, path: str) -> dict[str, str]:
    return {one["name"]: one.get("description") or "" for one in api.pages(f"/repos/{path}/labels")}


def _github_issues(api: Any, path: str) -> list[dict]:
    """The latest page of issues. GitHub lists the MRs between them, so a few pages may be needed."""
    found: list[dict] = []
    for page in range(1, MOST_PAGES + 1):
        asked = {"state": "all", "sort": "updated", "direction": "desc", "per_page": PAGE, "page": page}
        batch = api.call("GET", f"/repos/{path}/issues", **asked)
        found += [raw for raw in batch if "pull_request" not in raw]
        if len(batch) < PAGE or len(found) >= PAGE:
            break
    return found[:PAGE]


def _github_tickets(tool: GitHubIssues, project: str) -> Survey:
    path = tool.homes.paths[project]
    seen = [
        Seen(
            raw["title"],
            " ".join(filter(None, [raw["state"], raw.get("state_reason")])),
            raw.get("body") or "",
            [one["name"] for one in raw["labels"]],
            [one["login"] for one in raw.get("assignees") or []],
            values=_filled({"Type": raw.get("type"), "Milestone": raw.get("milestone")}),
        )
        for raw in _github_issues(tool.api, path)
    ]
    return Survey(seen, _github_labels(tool.api, path))


def _github_mrs(tool: GitHubCode, repo: str) -> Survey:
    base = f"/repos/{tool.projects[repo]}"
    listed = tool.api.pages(f"{base}/pulls", every=False, state="closed", sort="updated", direction="desc")
    seen = []
    for at, raw in enumerate(listed):
        reviewed = tool.api.call("GET", f"{base}/pulls/{raw['number']}/reviews") if at < REVIEWED else []
        author = (raw.get("user") or {}).get("login")
        asked = [one["login"] for one in raw.get("requested_reviewers") or []]
        wrote = [one["user"]["login"] for one in reviewed if one.get("user") and one["user"]["login"] != author]
        seen.append(
            Seen(
                raw["title"],
                "merged" if raw.get("merged_at") else "closed",
                raw.get("body") or "",
                [one["name"] for one in raw["labels"]],
                [one["login"] for one in raw.get("assignees") or []],
                list(dict.fromkeys([*asked, *wrote])),
                _filled({"Milestone": raw.get("milestone"), "Target branch": raw["base"]["ref"]}),
            )
        )
    note = f"Who reviewed is known of the latest {min(REVIEWED, len(listed))} only."
    return Survey(seen, _github_labels(tool.api, tool.projects[repo]), [note])


def _gitlab(tool: GitLabIssues | GitLabCode, base: str, what: str, state: str) -> Survey:
    listed = tool.api.pages(f"{base}/{what}", every=False, state=state, order_by="updated_at", sort="desc")
    kept = {
        "Type": "issue_type",
        "Weight": "weight",
        "Milestone": "milestone",
        "Epic": "epic",
        "Iteration": "iteration",
        "Due date": "due_date",
        "Target branch": "target_branch",
        "Squash": "squash",
    }
    seen = [
        Seen(
            raw["title"],
            raw["state"],
            raw.get("description") or "",
            raw["labels"],
            [one["username"] for one in raw.get("assignees") or []],
            [one["username"] for one in raw.get("reviewers") or []],
            _filled({title: raw.get(name) for title, name in kept.items()}),
        )
        for raw in listed
    ]
    return Survey(seen, {one["name"]: one.get("description") or "" for one in tool.api.pages(f"{base}/labels")})


JIRA_KNOWN = {
    *("summary", "description", "labels", "status", "assignee", "comment", "created", "updated", "lastViewed"),
    *("project", "watches", "votes", "worklog", "attachment", "issuelinks", "subtasks", "progress", "workratio"),
    *("aggregateprogress", "timetracking", "statuscategorychangedate", "resolutiondate", "creator"),
}


def _jira_tickets(tool: JiraIssues, project: str) -> Survey:
    call = tool.api.call
    titles = {one["id"]: one["name"] for one in call("GET", "/rest/api/2/field")}
    jql = f'project = "{project}" ORDER BY updated DESC'
    page = call("GET", "/rest/api/2/search", jql=jql, fields="*all,-comment,-worklog,-attachment", maxResults=PAGE)
    seen, links = [], Counter[str]()
    for raw in page["issues"]:
        held = raw["fields"]
        for link in held.get("issuelinks") or []:
            links[link["type"]["inward" if "inwardIssue" in link else "outward"]] += 1
        seen.append(
            Seen(
                held.get("summary") or "",
                held["status"]["name"],
                held.get("description") or "",
                held.get("labels") or [],
                _said(held.get("assignee")),
                values=_filled({titles.get(name, name): v for name, v in held.items() if name not in JIRA_KNOWN}),
            )
        )
    notes = [f"Links: {_counts(links.elements())}"] if links else []
    custom = {title: name for name, title in titles.items() if name.startswith("customfield_")}
    used = {name for one in seen for name in one.values if name in custom}
    if used:
        notes.append(f"Ids of the custom fields: {', '.join(f'{name} is {custom[name]}' for name in sorted(used))}")
    with suppress(NotFound):
        for kind in call("GET", f"{jira_project(project)}/statuses"):
            notes.append(f"A {kind['name']} can be: {', '.join(one['name'] for one in kind['statuses'])}")
    try:
        for kind in call("GET", jira_project(project)).get("issueTypes", []):
            if needed := tool._required(project, kind["id"]):
                notes.append(f"A new {kind['name']} also needs: {', '.join(needed)}")
    except (NotFound, ServiceError):
        notes.append("Jira doesn't say here what a new ticket needs.")
    return Survey(seen, {}, notes)


def _bitbucket_mrs(tool: BitbucketCode, repo: str) -> Survey:
    page = tool.api.call("GET", f"{tool._base(repo)}/pull-requests", state="MERGED", order="NEWEST", limit=PAGE)
    return Survey([
        Seen(
            raw["title"],
            "merged",
            raw.get("description") or "",
            reviewers=[one["user"]["name"] for one in raw.get("reviewers") or []],
            values={"Target branch": [raw["toRef"]["displayId"]]},
        )
        for raw in page["values"]
    ])


def _bitbucket_cloud_mrs(tool: BitbucketCloudCode, repo: str) -> Survey:
    page = tool.api.call(
        "GET", f"{tool._base(repo)}/pullrequests", state="MERGED", pagelen=50, fields="+values.reviewers"
    )
    return Survey([
        Seen(
            raw["title"],
            "merged",
            raw.get("description") or "",
            reviewers=[_short(one.get("nickname") or one.get("display_name")) for one in raw.get("reviewers") or []],
            values={"Target branch": [raw["destination"]["branch"]["name"]]},
        )
        for raw in page["values"]
    ])


def look(tool: Any, name: str) -> Survey | None:
    """What the tool shows of this project or repo, or None for a tool that this can't look through."""
    if own := getattr(tool, "survey", None):
        return own(name)
    if isinstance(tool, JiraIssues):
        return _jira_tickets(tool, name)
    if isinstance(tool, GitHubIssues):
        return _github_tickets(tool, name)
    if isinstance(tool, GitHubCode):
        return _github_mrs(tool, name)
    if isinstance(tool, GitLabIssues):
        return _gitlab(tool, gitlab._project(tool.homes.paths[name]), "issues", "all")
    if isinstance(tool, GitLabCode):
        return _gitlab(tool, tool._base(name), "merge_requests", "merged")
    if isinstance(tool, BitbucketCode):
        return _bitbucket_mrs(tool, name)
    if isinstance(tool, BitbucketCloudCode):
        return _bitbucket_cloud_mrs(tool, name)
    return None


def _headings(text: str) -> set[str]:
    text = re.sub(r"<!--.*?-->|```.*?```", "", text.replace("\r\n", "\n"), flags=re.DOTALL)
    return {_short(one[0] or one[1]) for one in HEADING.findall(text)}


def text(name: str, what: str, found: Survey) -> str:
    """The survey for an agent to read. It says how often, never why: that is for the agent to find out."""
    seen, used = found.seen, Counter(label for one in found.seen for label in one.labels)
    lines = [
        f"{name}: {what} looked at, the last changed first: {len(seen)}",
        f"States: {_counts(one.state for one in seen)}",
    ]
    lines.append("\nLabels, with how many have each and what the tool says it means:")
    for label, count in used.most_common(MOST):
        said = found.labels.get(label, "")
        lines.append(f"  {label}: {count}{f', {_short(said)!r}' if said else ''}")
    if len(used) > MOST:
        lines.append(f"  and {len(used) - MOST} more")
    if not used:
        lines.append("  none has any")
    if unused := [
        f"{label} ({_short(said)})" if said else label for label, said in found.labels.items() if label not in used
    ]:
        lines.append(f"On none of these: {', '.join(unused[:MOST])}{', and more' if len(unused) > MOST else ''}")
    for title, each in (("Assigned to", "people"), ("Reviewers", "reviewers")):
        lists = [getattr(one, each) for one in seen]
        if any(lists):
            lines.append(f"\n{title}: {_counts(who for one in lists for who in one)}. Nobody: {lists.count([])}")
    fields: dict[str, list[list[str]]] = {}
    for one in seen:
        for title, values in one.values.items():
            fields.setdefault(title, []).append(values)
    if fields:
        lines.append("\nOther fields, with how many have each filled in and the commonest values:")
        for title, held in sorted(fields.items(), key=lambda one: -len(one[1])):
            lines.append(f"  {title}: {len(held)}. {_counts((v for values in held for v in values), MOST_VALUES)}")
    headings = Counter(heading for one in seen for heading in _headings(one.text))
    if often := [heading for heading, count in headings.items() if count > 1 for _ in range(count)]:
        lines.append(f"\nHeadings in the text of more than one: {_counts(often)}")
    lines.append(f"No text at all: {sum(not one.text.strip() for one in seen)}")
    lines += [f"\n{note}" for note in found.notes]
    lines.append("\nThe latest titles:")
    lines += [f"  {_short(one.title)}" for one in seen[:MOST_TITLES]]
    return "\n".join(lines)
