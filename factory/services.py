"""Which tools hold the tickets and the code, from the [tickets] and [code] settings.

To add a tool, write its adapter (Issues or CodeHost, in factory/remote.py) and list it here.
"""

from collections.abc import Callable, Mapping
from typing import TypeVar

from factory.bitbucket import BitbucketCode
from factory.github import GitHubCode, GitHubIssues
from factory.gitlab import GitLabCode, GitLabIssues
from factory.jira import JiraIssues
from factory.remote import CodeHost, HostedTracker, Issues
from factory.tracker import FileTracker, Tracker

TICKETS: dict[str, type[Issues]] = {"jira": JiraIssues, "github": GitHubIssues, "gitlab": GitLabIssues}
CODE: dict[str, type[CodeHost]] = {"gitlab": GitLabCode, "github": GitHubCode, "bitbucket": BitbucketCode}
FILE = "file"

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


def code(cfg: dict) -> CodeHost:
    return _connect("code", CODE, cfg.get("code", {}), cfg)


def is_file(cfg: dict) -> bool:
    return _ticket_settings(cfg)["kind"] == FILE


def make_tracker(cfg: dict, user: str = "", also: Callable[[str], list[str]] = lambda key: []) -> Tracker:
    if is_file(cfg):
        return FileTracker(cfg["tickets"]["path"], user)
    return HostedTracker(tickets(cfg), code(cfg), also)


def names(cfg: dict) -> list[str]:
    """What a person calls the tools these settings use: one name when one tool holds both."""
    if is_file(cfg):
        return list(FileTracker.plays)
    wanted, kind = _ticket_settings(cfg)["kind"], cfg.get("code", {}).get("kind")
    return list(dict.fromkeys([TICKETS[wanted].name if wanted in TICKETS else "Tickets",
                               CODE[kind].name if kind in CODE else "Code"]))
