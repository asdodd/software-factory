"""Which tools hold the tickets and the code, from the [tickets] and [code] settings.

To add a tool, write its adapter (Issues or CodeHost, in factory/remote.py) and list it here.
"""

import os
import re
import shutil
import subprocess
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import TypeVar
from urllib.parse import urlsplit

from factory import add_ons
from factory.bitbucket import CLOUD_HOST, BitbucketCloudCode, BitbucketCode
from factory.github import GitHubCode, GitHubIssues
from factory.gitlab import GitLabCode, GitLabIssues
from factory.jira import JiraIssues
from factory.remote import CodeHost, HostedTracker, Issues
from factory.tracker import REAL, Branch, FileTracker, LabelSet, Tracker
from factory.version import KIT, hosted_at

OWN_TICKETS: dict[str, type[Issues]] = {"jira": JiraIssues, "github": GitHubIssues, "gitlab": GitLabIssues}
OWN_CODE: dict[str, type[CodeHost]] = {
    "gitlab": GitLabCode,
    "github": GitHubCode,
    "bitbucket": BitbucketCode,
    "bitbucket-cloud": BitbucketCloudCode,
}
TICKETS: dict[str, type[Issues]] = add_ons.merged("tickets", OWN_TICKETS)
CODE: dict[str, type[CodeHost]] = add_ons.merged("code", OWN_CODE)
FILE = "file"
SITES = {"github": "https://github.com", "bitbucket-cloud": f"https://{CLOUD_HOST}"}

Adapter = TypeVar("Adapter", Issues, CodeHost)


def _ticket_settings(cfg: dict) -> dict:
    """[tickets], where a kind that is left out means the code's own tool, at the code's address."""
    mine, code = cfg.get("tickets", {}), cfg.get("code", {})
    kind = mine.get("kind") or code.get("kind")
    same = kind == code.get("kind") and "url" not in mine
    return {**({k: code[k] for k in ("url", "token_env") if k in code} if same else {}), **mine, "kind": kind}


def _connect(section: str, kinds: Mapping[str, type[Adapter]], settings: dict, cfg: dict) -> Adapter:
    if "tracker" in cfg:
        raise SystemExit("[tracker] is now two sections, [tickets] and [code]: see factory.trackers.example.toml")
    kind = settings.get("kind")
    if not isinstance(kind, str) or kind not in kinds:
        raise SystemExit(f"[{section}] kind should be one of {', '.join(kinds)}, not {kind!r}")
    try:
        return kinds[kind].connect(settings, cfg.get("code", {}))
    except KeyError as e:
        raise SystemExit(f"[{section}] has no {e.args[0]}") from e


def tickets(cfg: dict) -> Issues:
    return _connect("tickets", TICKETS, _ticket_settings(cfg), cfg)


def projects(cfg: dict, kit: Path = KIT) -> dict[str, str]:
    """[code.projects], and the kit itself under its repo's name when the same tool hosts it."""
    settings = cfg.get("code", {})
    named = dict(settings.get("projects", {}))
    url = settings.get("url", SITES.get(settings.get("kind", ""), ""))
    home = hosted_at(kit) if named else None
    if home and home[0] == (urlsplit(url).hostname or "").removeprefix("api.") and home[1] not in named.values():
        named.setdefault(home[1].rsplit("/", 1)[-1], home[1])
    return named


def code(cfg: dict) -> CodeHost:
    settings = cfg.get("code", {})
    if "projects" in settings:
        settings = {**settings, "projects": projects(cfg)}
    return _connect("code", CODE, settings, cfg)


def repos_in(cfg: dict, where: str) -> list[tuple[str, bool]]:
    """(path, whether it is archived) of every repo in a group, or of a repo and its submodules."""
    if is_file(cfg):
        return FileTracker(cfg["tickets"]["path"]).repos_in(where)
    return code({**cfg, "code": {**cfg.get("code", {}), "projects": projects(cfg)}}).repos_in(where)


def branch_only_set(cfg: dict) -> list[str]:
    """[code] branch_only as written: repos, and groups or projects that stand for every repo in them."""
    named = cfg.get("code", {}).get("branch_only", [])
    if not isinstance(named, list) or not all(isinstance(name, str) for name in named):
        raise TypeError("[code] branch_only should be a list of repo names")
    return named


def group_of(name: str) -> str:
    """web/apps, for web/apps/ and web/apps/* too."""
    return name.removesuffix("*").rstrip("/").lower()


def stands_for(name: str, paths: Mapping[str, str]) -> list[str]:
    """The repos an entry of branch_only means: the one with that name, or those at or under that path."""
    if name in paths:
        return [name]
    at = group_of(name)
    return [one for one, path in paths.items() if at and f"{path.lower()}/".startswith(f"{at}/")]


def branch_only(cfg: dict) -> list[str]:
    """The names of the repos that get a branch and no MR until a person asks."""
    paths = projects(cfg)
    each = [stands_for(name, paths) or ([] if "/" in name else [name]) for name in branch_only_set(cfg)]
    return list(dict.fromkeys(one for names in each for one in names))


def target_lists(cfg: dict) -> dict[str, list[str]]:
    """[code.targets]: the branches of a repo that get work, the usual one first. One may be written as text."""
    named = cfg.get("code", {}).get("targets", {})
    wrong = TypeError("[code.targets] should give a branch, or a list of branches, for each repo")
    if not isinstance(named, dict):
        raise wrong
    found = {repo: as_list(value) for repo, value in named.items()}
    if not all(listed and all(isinstance(one, str) and one for one in listed) for listed in found.values()):
        raise wrong
    return found


def as_list(value: object) -> list:
    return list(value) if isinstance(value, (list, tuple)) else [value]


def targets(cfg: dict) -> dict[str, str]:
    """The usual branch of each repo in [code.targets]: where its work starts from and goes to."""
    return {repo: listed[0] for repo, listed in target_lists(cfg).items()}


def picked(listed: Mapping[str, str | Sequence[str]], named: Sequence[str] = ()) -> dict[str, list[str]]:
    """The branches of each repo that a ticket is for: those it names, else the usual one."""
    found = {}
    for repo, value in listed.items():
        known = as_list(value)
        found[repo] = [one for one in known if one in named] or known[:1]
    return found


def usual(listed: Mapping[str, str | Sequence[str]], named: Sequence[str] = ()) -> dict[str, str]:
    """The branch a ticket's clone of each repo starts from."""
    return {repo: branches[0] for repo, branches in picked(listed, named).items()}


def own_branch(key: str, at: int) -> str:
    """The ticket's branch for the MR into its at-th branch of a repo, counted from 0."""
    return f"ai/{key}-{at}" if at else f"ai/{key}"


def target_of(listed: Mapping[str, str | Sequence[str]], named: Sequence[str], repo: str, key: str, name: str) -> str:
    """The branch that `name`, one of the ticket's own branches, goes into. "" is the default branch."""
    branches = picked(listed, named).get(repo, [""])
    part = name.removeprefix(f"ai/{key}").removeprefix("-")
    return branches[min(int(part), len(branches) - 1) if part.isdigit() else 0]


def ticket_of(branch: str) -> str:
    """The ticket that a branch of the factory's belongs to, or "" for any other branch."""
    found = re.fullmatch(r"ai/(.+?-\d+)(?:-\d+)?", branch)
    return found[1] if found else ""


def targets_note(
    listed: Mapping[str, str | Sequence[str]],
    reviews: bool = False,
    key: str = "",
    named: Sequence[str] = (),
    triage: bool = False,
) -> str:
    """What an agent is told about them. It goes before what a skill or a repo's profile says. A reviewer changes
    nothing, so it isn't told how to update a branch."""
    said = []
    for repo, branches in picked(listed, named).items():
        first, known = branches[0], as_list(listed[repo])
        if reviews:
            said += [
                f"The target branch of {repo} is {branch}: read the change as "
                f"origin/{branch}...{f'origin/{own_branch(key, at)}' if at else 'HEAD'}, and merge nothing."
                for at, branch in enumerate(branches)
            ]
            continue
        if len(branches) == 1:
            said.append(
                f"The target branch of {repo} is {first}, not its default branch or the one its profile names. Start "
                f"from origin/{first}, merge that one in to update, pass --base origin/{first} to gates and format, "
                f"and open the MR against {first}."
            )
        else:
            each = ", ".join(f"{own_branch(key, at)} into {branch}" for at, branch in enumerate(branches))
            said.append(
                f"{key} is for these branches of {repo}: {', '.join(branches)}. Open one MR into each: {each}. Each "
                "of these branches starts from origin/<the branch it goes into> and holds only its own commits "
                "(cherry-pick the change across). Merge that one in to update, and pass --base origin/<it> to gates "
                "and format."
            )
        if triage and len(known) > 1 and not set(named) & set(known):
            said.append(
                f"{repo} gets work on {', '.join(known)}, and {key} has no `Branches:` line that says which. At "
                f"triage, tell from the ticket which it is for, and ask only if you can't. {first} is the usual one. "
                "Write `Branches:` with your answer in STATE.md, and start from that branch."
            )
    return "\n".join(said)


def branch_only_note(key: str, listed: list[str], repos: list[str]) -> str:
    """What an agent is told about them. The ticket's own come first; triage may add another later."""
    if not listed:
        return ""
    mine = ", ".join(name for name in repos if name in listed)
    others = ", ".join(name for name in listed if name not in repos)
    rule = "push the branch and open no MR (factory.tool, gh or glab) unless a person asks"
    if not mine:
        return f"Branch-only repos: {others}. If {key} changes one, {rule}."
    later = f" The same holds for {others}, if {key} turns out to change one." if others else ""
    return f"Branch-only repos of {key}: {mine}. There, {rule}.{later}"


def tokens(cfg: dict, kept: Mapping[str, str] | None = None) -> dict[str, str]:
    """What the supervisor and the board need to reach the ticket and code tools. `kept` is used for what the
    environment lacks."""
    sections = [cfg.get(name, {}) for name in ("tickets", "code")]
    names = {section["token_env"] for section in sections if "token_env" in section}
    names |= {"JIRA_TOKEN", "GITLAB_TOKEN", "GITHUB_TOKEN", "BITBUCKET_TOKEN"} | token_names(cfg)
    known = {**(kept or {}), **os.environ}
    found = {name: known[name] for name in names if name in known}
    needed = next((s.get("token_env", "GITHUB_TOKEN") for s in sections if s.get("kind") == "github"), "")
    if needed and needed not in found and shutil.which("gh"):
        said = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True)
        if said.returncode == 0:
            found[needed] = said.stdout.strip()
    return found


def adopt_tokens(cfg: dict, kept: Mapping[str, str]) -> None:
    """Take up a token that was added after this process started."""
    if is_file(cfg):
        return
    os.environ.update({name: value for name, value in tokens(cfg, kept).items() if name not in os.environ})


def token_env(kind: str) -> str:
    """The variable that holds a tool's token when its settings name none."""
    return f"{kind.partition('-')[0].upper()}_TOKEN"


def token_names(cfg: dict) -> set[str]:
    """The environment variables that hold the tokens of the tools in use."""
    used = (_ticket_settings(cfg), cfg.get("code", {}))
    return {
        section.get("token_env", token_env(section["kind"]))
        for section in used
        if section.get("kind") and section["kind"] != FILE
    }


def is_file(cfg: dict) -> bool:
    return _ticket_settings(cfg)["kind"] == FILE


def label_set(cfg: dict) -> LabelSet:
    return LabelSet(cfg.get("tickets", {}).get("labels", REAL))


def make_tracker(
    cfg: dict,
    user: str = "",
    also: Callable[[str], list[str]] = lambda key: [],
    branch_conflict: Callable[[Branch], bool | None] = lambda branch: None,
) -> Tracker:
    if is_file(cfg):
        return FileTracker(cfg["tickets"]["path"], user)
    return HostedTracker(tickets(cfg), code(cfg), also, branch_conflict, label_set(cfg))


def names(cfg: dict) -> list[str]:
    """What a person calls the tools these settings use: one name when one tool holds both."""
    if is_file(cfg):
        return list(FileTracker.plays)
    wanted, kind = _ticket_settings(cfg)["kind"], cfg.get("code", {}).get("kind")
    return list(
        dict.fromkeys(
            [TICKETS[wanted].name if wanted in TICKETS else "Tickets", CODE[kind].name if kind in CODE else "Code"]
        )
    )
