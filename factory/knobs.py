"""The settings a person can change on the board, and how one is changed in factory.toml.

Only what is listed here can be changed. Commands and the names of tokens stay out: the file changes those. A
change touches only its own lines, so comments and order stay as they are.
"""

import json
import os
import re
import tomllib
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from factory import environments, found, needed, project_notes, services, team
from factory.choosing import EFFORTS
from factory.config import DEFAULT_AGENT, DEFAULTS, PREFIX, applied, control_folder, derived, with_standards
from factory.hook import FACTORY_RUN
from factory.setup import NAME as REPO_NAME
from factory.setup import PATH as REPO_PATH
from factory.setup import TOKENS, Refused, _fits, _url, key_text, toml, value_text
from factory.store import locked, write_atomic
from factory.tracker import UNASSIGNED

COUNT, NUMBER, SWITCH, CHOICE, NAMES, REPOS, TEXT = "count", "number", "switch", "choice", "names", "repos", "text"
URL, PATH, BRANCHES = "url", "path", "branches"
TARGETS = "targets"
TARGET_LINE = re.compile(r"([^\s:=]+)\s*[:=](.*)")
MODEL, RANKING = "model", "ranking"
NAME = re.compile(r"[^\s,\"'\\]+")
Place = tuple[str, ...]
MOST = 1_000_000


def _always(cfg: dict) -> bool:
    return True


@dataclass(frozen=True)
class Knob:
    """`low` is the least a number can be. A setting that is `needed` can't be emptied. The page leaves one out while
    `when` says that the other settings give it nothing to do. `find` says where to look its value up, and `says`
    replaces `meaning`, both by the tool in use: the code tool or the ticket tool, as `tool` says."""

    name: str
    title: str
    meaning: str
    kind: str = COUNT
    unit: str = ""
    low: float = 0
    choices: Mapping[str, str] = field(default_factory=dict)
    needed: bool = False
    when: Callable[[dict], bool] = _always
    find: Mapping[str, str] = field(default_factory=dict)
    says: Mapping[str, str] = field(default_factory=dict)

    @property
    def path(self) -> Place:
        return tuple(self.name.split("."))

    @property
    def tool(self) -> str:
        """Whose help this follows: "code" or "tickets"."""
        ticketed = self.path[0] in ("tickets", "scope") and self.name not in (
            "scope.repos",
            "scope.people",
            "scope.reviewers",
        )
        return "tickets" if ticketed else "code"


CODE_TOOLS = {
    "": "Pick One",
    "github": "GitHub",
    "gitlab": "GitLab",
    "bitbucket": "Bitbucket Data Center",
    "bitbucket-cloud": "Bitbucket Cloud",
}
TICKET_TOOLS = {"": "Same as the Code", "jira": "Jira", "github": "GitHub", "gitlab": "GitLab"}
CODE_TOOLS |= {kind: tool.name for kind, tool in services.CODE.items() if kind not in services.OWN_CODE}
TICKET_TOOLS |= {kind: tool.name for kind, tool in services.TICKETS.items() if kind not in services.OWN_TICKETS}
CLAIM = {"pick": "You pick them", "auto": "By itself, the most urgent first"}
MODE = {"mine": "Assigned to you", "mine+unassigned": "Assigned to you or to nobody", "any": "Assigned to anyone"}
EFFORT = {
    "": "Agent Program's Default",
    **{one: one.capitalize() if one != "xhigh" else "Extra High" for one in EFFORTS},
}
EFFORT_AS_BUILD = {**EFFORT, "": "Same as the Build"}


NO_EFFORT = (
    " With Agent Program's Default, no effort is passed, so Claude Code or Codex, whichever runs the agent, uses its"
    " own default."
)


def _you(named: str) -> str:
    return (
        f"Your {named}. Your full name won't work. The factory takes the tickets assigned to this name, and a comment"
        " by it can approve a plan and tell an agent what to do."
    )


def _issue_projects(site: str, prefix: str) -> str:
    return (
        f"Which {site} issues to take tickets from: the short names of the repos that hold them, with commas between"
        f" them. With a Ticket Repo, it is that repo's key prefix, such as {prefix}."
    )


def code_tool(cfg: dict) -> str:
    return cfg.get("code", {}).get("kind") or ""


def ticket_tool(cfg: dict) -> str:
    return cfg.get("tickets", {}).get("kind") or code_tool(cfg)


def _set(cfg: dict, section: str, key: str) -> bool:
    return bool(cfg.get(section, {}).get(key))


def _added(tool: str, every: Mapping[str, Any], own: Mapping[str, Any]) -> bool:
    """Whether a plug-in brought the tool. The kit can't tell if it needs an address, so that setting shows."""
    return tool in every and tool not in own


def _code_has_address(cfg: dict) -> bool:
    tool = code_tool(cfg)
    return tool in needed.ADDRESSED or _added(tool, services.CODE, services.OWN_CODE) or _set(cfg, "code", "url")


def _tickets_have_address(cfg: dict) -> bool:
    tool = ticket_tool(cfg)
    apart = tool == "jira" or (tool in needed.ADDRESSED and tool != code_tool(cfg))
    return apart or _added(tool, services.TICKETS, services.OWN_TICKETS) or _set(cfg, "tickets", "url")


def _tickets_are_issues(cfg: dict) -> bool:
    return ticket_tool(cfg) in PREFIX or _set(cfg, "tickets", "issues")


def _projects_are_picked(cfg: dict) -> bool:
    return ticket_tool(cfg) not in PREFIX or _set(cfg, "scope", "projects")


def _choosing(cfg: dict) -> dict:
    found = cfg.get("agent", {}).get("choose", {})
    return found if isinstance(found, dict) else {}


def _by_limits(cfg: dict) -> bool:
    return bool(_choosing(cfg).get("by_limits"))


def _chooses(cfg: dict) -> bool:
    return bool(_choosing(cfg).get("by_difficulty")) or _by_limits(cfg)


def _several_agents(cfg: dict) -> bool:
    most = now(cfg, KNOBS["supervisor.max_agents"])[0]
    return not isinstance(most, (int, float)) or most > 1


def _holds_news(cfg: dict) -> bool:
    return now(cfg, KNOBS["agent.quiet_minutes"])[0] != 0


def _watches(cfg: dict) -> bool:
    return bool(cfg.get("environments", {}).get("list"))


REPO_ADDRESS = {
    "github": "The repo at github.com/team/portal is team/portal.",
    "gitlab": "The repo at gitlab.example.com/team/apps/portal is team/apps/portal.",
    "bitbucket": "The repo at bitbucket.example.com/projects/TEAM/repos/portal is TEAM/portal.",
    "bitbucket-cloud": "The repo at bitbucket.org/team/portal is team/portal.",
}

GROUPS: tuple[tuple[str, tuple[Knob, ...]], ...] = (
    (
        "Your Tools",
        (
            Knob("code.kind", "Code Tool", "Where your code is.", CHOICE, choices=CODE_TOOLS),
            Knob(
                "code.url",
                "Code Address",
                "The web address of your code tool.",
                URL,
                when=_code_has_address,
                find={
                    "github": "Only GitHub Enterprise needs one. It is the address before the organization's name.",
                    "bitbucket-cloud": "Leave it empty. Bitbucket Cloud is always at bitbucket.org.",
                    "gitlab": (
                        "Open any repo. For https://gitlab.example.com/team/portal it is https://gitlab.example.com."
                    ),
                    "bitbucket": (
                        "Open any repo. For https://bitbucket.example.com/projects/TEAM/repos/portal it is "
                        "https://bitbucket.example.com."
                    ),
                },
            ),
            Knob("tickets.kind", "Ticket Tool", "Where your tickets are.", CHOICE, choices=TICKET_TOOLS),
            Knob(
                "tickets.url",
                "Ticket Address",
                "The web address of your ticket tool.",
                URL,
                when=_tickets_have_address,
                find={
                    "github": "Only GitHub Enterprise needs one. It is the address before the organization's name.",
                    "jira": (
                        "Open any ticket. For https://jira.example.com/browse/PROJ-12 it is https://jira.example.com."
                    ),
                    "gitlab": (
                        "Open any issue. For https://gitlab.example.com/team/portal/-/issues/12 it is "
                        "https://gitlab.example.com."
                    ),
                },
            ),
            Knob(
                "tickets.issues",
                "Ticket Repo",
                "Set this if one repo's issues hold every ticket. Leave it empty if each repo holds its own.",
                PATH,
                when=_tickets_are_issues,
                find={
                    "github": "Tickets at github.com/team/tickets/issues are in team/tickets.",
                    "gitlab": "Tickets at gitlab.example.com/team/tickets/-/issues are in team/tickets.",
                },
            ),
            Knob(
                "scope.user",
                "You",
                _you("username in the ticket tool"),
                TEXT,
                needed=True,
                find={
                    "github": "Click your picture at the top right of GitHub. It is the name at the top.",
                    "gitlab": "Click your picture in GitLab. It is the name after the @, without the @.",
                    "jira": "Click your picture in Jira, then Profile. It is the Username.",
                    "bitbucket": "Bitbucket holds no tickets here. Pick the Ticket Tool first.",
                    "bitbucket-cloud": "Bitbucket holds no tickets here. Pick the Ticket Tool first.",
                },
                says={
                    "github": _you("GitHub username, such as ann-lee"),
                    "gitlab": _you("GitLab username, such as ann-lee, without the @"),
                    "jira": _you("Jira username, such as alee"),
                },
            ),
            Knob(
                "scope.repos",
                "Repos",
                "The repos the factory works in, with commas between them. Add one by its path, or as name=path. "
                "The path's last part becomes its short name. Import Repos beside it adds a whole group or project.",
                REPOS,
                needed=True,
                find=REPO_ADDRESS,
            ),
            Knob(
                "code.branch_only",
                "Branch Only",
                "Those of your Repos that aren't yours to open MRs in, such as a contractor's. The agent pushes a "
                "branch there and opens an MR only when you ask. Name single repos, or a whole group or project by its "
                "path, such as team/contractors/. Every repo in it then counts, also one you add to Repos later. "
                "Import Repos beside it brings in a whole group or project as branch only.",
                BRANCHES,
                find={
                    "github": "For everything at github.com/acme, write acme/.",
                    "gitlab": "For everything in gitlab.example.com/team/contractors, write team/contractors/.",
                    "bitbucket": "For every repo of the project at bitbucket.example.com/projects/ACME, write ACME/.",
                    "bitbucket-cloud": "For everything at bitbucket.org/acme, write acme/.",
                },
            ),
            Knob(
                "code.targets",
                "Branches",
                "The branches of each repo that get work, the usual one first, one repo to a line. A repo with nothing "
                "after its name uses its default branch. A ticket picks others with a line such as "
                "Branches: release/2.x.",
                TARGETS,
                when=lambda cfg: bool(cfg.get("scope", {}).get("repos")),
                find=dict.fromkeys(REPO_ADDRESS, "A line reads like this: portal: main, release/2.x"),
            ),
            Knob(
                "scope.projects",
                "Ticket Projects",
                "The projects of your ticket tool to take tickets from, with commas between them.",
                NAMES,
                needed=True,
                when=_projects_are_picked,
                find={
                    "jira": "Look at a ticket's key. For PROJ-12 it is PROJ.",
                    "github": "Look at a ticket's key. Issue 12 of the repo portal is portal-12, so it is portal.",
                    "gitlab": "Look at a ticket's key. Issue 12 of the repo portal is portal-12, so it is portal.",
                },
                says={
                    "jira": "The Jira projects to take tickets from, with commas between them.",
                    "github": _issue_projects("GitHub", "GH"),
                    "gitlab": _issue_projects("GitLab", "GL"),
                },
            ),
        ),
    ),
    (
        "Limits",
        (
            Knob(
                "supervisor.max_tickets",
                "Claimed Tickets",
                "The most tickets the factory holds at once, from the claim until merge and cleanup. Tickets "
                "waiting for you or CI count too, so set it higher than Agents Working. Conversations you "
                "started don't count.",
                low=1,
            ),
            Knob(
                "supervisor.max_agents",
                "Agents Working",
                "The most agents that work at the same time. Other claimed tickets wait for a turn. More "
                "finishes sooner but uses up your model's limit faster and needs more memory.",
                low=1,
            ),
            Knob(
                "supervisor.max_per_model",
                "Agents on One Model",
                "Example: with 4 agents working and 2 here, at most 2 use the same model at once, and the others "
                "wait. This helps when one model allows few requests. 0 means there is no such limit.",
                when=_several_agents,
            ),
        ),
    ),
    (
        "Ticket Handling",
        (
            Knob(
                "supervisor.claim",
                "Claiming",
                "How a ticket gets started. With You pick them, press Claim or Line Up, or start its plan. "
                "With By itself, any ready ticket starts when there is room.",
                CHOICE,
                choices=CLAIM,
            ),
            Knob(
                "supervisor.finish_merged",
                "Finish Merged",
                "When on, the agent finishes once all of a ticket's MRs are merged, and its folders and "
                "branches are cleaned up. You still close the ticket. When off, the agent stays until you "
                "close it, and Clean Up waits for you.",
                SWITCH,
            ),
            Knob(
                "supervisor.terminal",
                "Terminal in the Page",
                "When on, the panel of an agent's conversation has an Open Terminal button, which opens that "
                "conversation in your agent program inside the page. Whoever has the board's link can then type "
                "into it.",
                SWITCH,
            ),
            Knob(
                "code.mr_template",
                "MR Template",
                "What an agent does in a repo that has its own MR template. Follow the Repo's Template keeps its"
                " headings, order and checkboxes. Use Ours, and Answer Theirs keeps the factory's sections and answers"
                " each question of the repo's template in them. A repo without a template always gets ours.",
                CHOICE,
                choices=project_notes.WAYS,
            ),
            Knob(
                "supervisor.lesson_hours",
                "Lesson Runs",
                "Agents note what the factory made hard for them. This often, one agent run turns those notes into "
                "one MR that improves the factory. That run uses tokens or requests like any other. Without new "
                "notes, nothing runs. 0 turns it off.",
                unit="hours",
            ),
            Knob(
                "scope.mode",
                "Tickets",
                "Whose ai-ready tickets Up Next lists, from your repos and projects. Claiming an unassigned "
                "one assigns it to you.",
                CHOICE,
                choices=MODE,
            ),
        ),
    ),
    (
        "People",
        (
            Knob(
                "scope.people",
                "Your Other Usernames",
                "Only accounts that are yours, if your name differs between tools, such as ann in the ticket tool and"
                " ann-lee in the code tool. A comment from one counts as your own: it can approve a plan and tell an"
                " agent what to do. Don't add other people here. To let them ask for changes, use Approved Reviewers.",
                NAMES,
                find={
                    "bitbucket-cloud": (
                        "Bitbucket Cloud names you by your account's uuid. https://api.bitbucket.org/2.0/user shows it."
                    ),
                },
            ),
            Knob(
                "scope.reviewers",
                "Approved Reviewers",
                "Usernames in the code tool whose comments on an MR can ask the agent for changes. They must also be"
                " able to push to its repo. Left empty, anyone who can push can ask. Your own comments always count.",
                NAMES,
                find={
                    "bitbucket-cloud": (
                        "Bitbucket Cloud names an account by its uuid. https://api.bitbucket.org/2.0/users/ and then"
                        " the account's id shows it."
                    ),
                },
            ),
            Knob(
                "scope.ignore",
                "Bots",
                "Usernames whose comments never wake an agent, such as a coverage bot. Each wake costs requests.",
                NAMES,
            ),
        ),
    ),
    (
        "Models",
        (
            Knob(
                "agent.models.work",
                "Build Model",
                "The model that builds the change and answers comments. Every other step uses it unless you pick one"
                " for that step.",
                MODEL,
                needed=True,
            ),
            Knob(
                "agent.efforts.work",
                "Build Effort",
                "How hard that model thinks. More effort takes longer and uses more of your limit." + NO_EFFORT,
                CHOICE,
                choices=EFFORT,
            ),
            Knob(
                "agent.models.review",
                "Review Model",
                "The model that reviews the finished MR. One that differs from the Build Model catches other mistakes.",
                MODEL,
                needed=True,
            ),
            Knob(
                "agent.efforts.review",
                "Review Effort",
                "How hard the review model thinks." + NO_EFFORT,
                CHOICE,
                choices=EFFORT,
            ),
            Knob(
                "agent.models.triage",
                "Triage Model",
                "The model that reads a new ticket and decides how hard it is. A cheap one is enough. If empty, it is"
                " the Build Model.",
                MODEL,
            ),
            Knob(
                "agent.efforts.triage",
                "Triage Effort",
                "How hard the triage model thinks.",
                CHOICE,
                choices=EFFORT_AS_BUILD,
            ),
            Knob(
                "agent.models.plan",
                "Plan Model",
                "The model that plans the change. If empty, it is the Build Model.",
                MODEL,
            ),
            Knob(
                "agent.efforts.plan", "Plan Effort", "How hard the plan model thinks.", CHOICE, choices=EFFORT_AS_BUILD
            ),
            Knob(
                "agent.choose.by_difficulty",
                "Pick by Difficulty",
                "When on, triage decides whether a ticket is easy, medium or hard. Easy ones are planned and built "
                "by the next cheaper model in the ranking, hard ones by the next better one. Medium ones use your "
                "defaults. When off, every ticket uses your defaults.",
                SWITCH,
            ),
            Knob(
                "agent.choose.by_limits",
                "Save Limits",
                "When on, a limit that runs low moves work to another model. A low weekly limit of a subscription "
                "moves it to the next cheaper model. A model with few requests left hands over to the nearest one in "
                "the ranking that has enough. When off, limits change nothing.",
                SWITCH,
            ),
            Knob(
                "agent.choose.ranking",
                "Model Ranking",
                "Your models, the best first. Only Pick by Difficulty and Save Limits use this ranking, and they only"
                " move to a model in Your Ranking. Import Models at the top asks your tool which models you have.",
                RANKING,
            ),
            Knob(
                "agent.choose.below_percent",
                "Save From",
                "Save Limits starts when this much of a limit is left.",
                NUMBER,
                "%",
                when=_by_limits,
            ),
            Knob(
                "agent.choose.lowest_model",
                "Lowest Model",
                "The two switches never pick a model below this one in the ranking. If empty, they can go to its end.",
                MODEL,
                when=_chooses,
            ),
            Knob(
                "agent.choose.lowest_effort",
                "Lowest Effort",
                "The two switches never lower the effort below this. With No minimum, they can go down to the lowest"
                " one the model has.",
                CHOICE,
                choices={**EFFORT, "": "No minimum"},
                when=_chooses,
            ),
            Knob(
                "agent.max_reviews",
                "Reviews of One MR",
                "The most reviews of one MR. The first always runs, and another follows a major change. "
                "Tickets that triage calls easy get no second one. Your request, or a conflict fix that "
                "changes what the code does, gets a review anyway.",
            ),
        ),
    ),
    (
        "Timing",
        (
            Knob(
                "agent.quiet_minutes",
                "Hold News For",
                "The agent gets other people's comments once nobody has written for this long. Your own go to"
                " it at once. 0 means no wait.",
                NUMBER,
                "min",
            ),
            Knob(
                "agent.max_hold_minutes",
                "Hold News at Most",
                "If people keep writing, comments are held at most this long.",
                NUMBER,
                "min",
                when=_holds_news,
            ),
            Knob(
                "supervisor.look_seconds",
                "Quick Look",
                "How often the factory asks your tools for news while a ticket is claimed. Lower notices "
                "comments and merges sooner but sends more requests. At least 5.",
                NUMBER,
                "sec",
                5,
            ),
            Knob(
                "supervisor.idle_look_seconds",
                "Look When Idle",
                "How often it asks when no ticket is claimed. At least 5.",
                NUMBER,
                "sec",
                5,
            ),
            Knob(
                "supervisor.poll_minutes",
                "Full Look",
                "How often the factory rereads everything about a claimed ticket. This catches what Quick Look missed.",
                NUMBER,
                "min",
            ),
            Knob(
                "supervisor.conflict_minutes",
                "Conflicts",
                "How often open MRs are checked for merge conflicts. A conflict wakes the MR's agent to fix "
                "it. The check uses no model.",
                NUMBER,
                "min",
            ),
        ),
    ),
    (
        "Failures",
        (
            Knob(
                "agent.wake_timeout_minutes",
                "Longest Run",
                "A run that takes longer than this is stopped and counts as failed. Set it well above your "
                "slowest build and tests.",
                NUMBER,
                "min",
                1,
            ),
            Knob(
                "supervisor.lease_minutes",
                "Silent Agent",
                "A working agent reports that it is alive. After this long with no report, it is restarted.",
                NUMBER,
                "min",
                2,
            ),
            Knob(
                "supervisor.stuck_minutes",
                "May Be Stuck",
                "The board highlights a ticket on which nothing has happened for this long although it should go on "
                "by itself. One that waits for a person gets 24 times as long: a day for 60 minutes. 0 turns it off.",
                NUMBER,
                "min",
            ),
            Knob(
                "supervisor.max_failures",
                "Failed Runs",
                "After this many failed runs in a row, the ticket stops retrying and moves to Needs You.",
                low=1,
            ),
            Knob(
                "supervisor.max_restarts",
                "Restarts",
                "How many times a silent agent is restarted before its ticket moves to Needs You. 0 moves it "
                "there at once.",
            ),
            Knob(
                "agent.max_auto_wakes",
                "Runs Without You",
                "The most runs in a row without a word from you. Then the ticket stops and asks whether to go"
                " on. This keeps a stuck ticket from using up your limit.",
                low=1,
            ),
        ),
    ),
    (
        "Environments",
        (
            Knob(
                "environments.every_minutes",
                "Check Every",
                "How often the factory checks the environments on Environment Health.",
                NUMBER,
                "min",
                0.5,
                when=_watches,
            ),
            Knob(
                "environments.keep_days",
                "Keep Numbers For",
                "How far back Monitoring's charts and history can go. Older numbers are deleted.",
                unit="days",
                low=1,
                when=_watches,
            ),
        ),
    ),
)
KNOBS = {knob.name: knob for _, knobs in GROUPS for knob in knobs}


def idle(cfg: dict, typed: Mapping[str, Any]) -> list[str]:
    """The settings that would do nothing with these typed ones in place, saved or not."""
    for name, said in typed.items():
        try:
            meant = float(said) if KNOBS[name].kind in (COUNT, NUMBER) and said else said
        except (TypeError, ValueError):
            continue
        cfg = _with(cfg, KNOBS[name].path, None if meant == "" else meant)
    return [knob.name for knob in KNOBS.values() if not knob.when(cfg)]


def with_paths(said: Any) -> tuple[Any, dict[str, str]]:
    """What was typed for Repos, as short names, and the paths that were given with some of them."""
    listed = said.split(",") if isinstance(said, str) else said
    if not isinstance(listed, list) or not all(isinstance(one, str) for one in listed):
        return said, {}
    names, paths = [], {}
    for one in filter(None, (part.strip() for part in listed)):
        name, equals, path = one.partition("=")
        if equals or "/" in one:
            if not equals:
                name, path = one.rstrip("/").rsplit("/", 1)[-1], one.rstrip("/")
            name, path = name.strip(), path.strip()
            if not REPO_NAME.fullmatch(name) or not REPO_PATH.fullmatch(path):
                raise Refused("Repos should be paths such as team/portal, or name=path")
            paths[name] = path
        names.append(name)
    return names, paths


def _dropped(cfg: dict, changes: Mapping[str, Any], used: dict) -> dict[Place, None]:
    """What belonged to the tool that is being replaced. An address or a token of one tool must not reach another."""
    gone: dict[Place, None] = {}
    for section, stale in (("code", ("url",)), ("tickets", ("url", "issues", "project", "text_fields"))):
        name = f"{section}.kind"
        held = cfg.get(section, {})
        was = used.get(section, {}).get("kind") or (used.get("code", {}).get("kind") if section == "tickets" else None)
        if name not in changes:
            continue
        kind = changes[name] or changes.get("code.kind", used.get("code", {}).get("kind"))
        if was is None or kind == was:
            continue
        gone |= {(section, key): None for key in stale if key in held and f"{section}.{key}" not in changes}
        if kind in TOKENS and not _fits(held.get("token_env", ""), kind):
            gone[section, "token_env"] = None
    return gone


def _find(cfg: Any, path: Place) -> Any:
    for part in path:
        cfg = cfg.get(part) if isinstance(cfg, dict) else None
    return cfg


def standard(knob: Knob) -> Any:
    """What holds when factory.toml doesn't say."""
    every = {
        "supervisor": DEFAULTS,
        "agent": DEFAULT_AGENT,
        "scope": {"mode": UNASSIGNED},
        "environments": environments.settings({}),
        "code": {"mr_template": project_notes.FOLLOW},
    }
    return _find(every, knob.path)


def now(cfg: dict, knob: Knob, looked: Mapping[str, found.Found] = {}) -> tuple[Any, bool]:
    """(its value, whether factory.toml sets it or what else is in it says it). `looked` is what was found."""
    used = found.applied(cfg, looked) if knob.name in found.APPLIED else cfg
    if used is not cfg:
        return _find(used, knob.path), False
    cfg = {**cfg, "scope": {**cfg.get("scope", {}), **derived(cfg)}}
    given = _find(cfg, knob.path)
    return (standard(knob), False) if given is None else (given, True)


def _wrong(knob: Knob, what: str) -> Refused:
    return Refused(f"{knob.title} {what}")


def _number(knob: Knob, said: Any) -> float:
    try:
        value = float("on or off" if isinstance(said, bool) else said)
    except (TypeError, ValueError):
        raise _wrong(knob, "should be a number") from None
    whole = value.is_integer() if value == value and abs(value) != float("inf") else False
    if value > MOST:
        raise _wrong(knob, f"should be at most {MOST}")
    if (knob.kind == COUNT and not whole) or not value >= knob.low:
        kind = "a whole number" if knob.kind == COUNT else "a number"
        raise _wrong(knob, f"should be {kind} of at least {knob.low:g}")
    return int(value) if whole else value


def _names(knob: Knob, said: Any, repos: set[str]) -> list[str]:
    listed = said.split(",") if isinstance(said, str) else said
    if not isinstance(listed, list) or not all(isinstance(one, str) for one in listed):
        raise _wrong(knob, "should be names with commas between them")
    names = list(dict.fromkeys(one.strip() for one in listed if one.strip()))
    if odd := [one for one in names if not NAME.fullmatch(one)]:
        raise _wrong(knob, f"can't hold {odd[0]!r}")
    named = [one for one in names if knob.kind == REPOS or "/" not in one]
    if knob.kind in (REPOS, BRANCHES) and (unknown := [one for one in named if one not in repos]):
        raise _wrong(
            knob,
            f"can't name {', '.join(unknown)}: the repos are {', '.join(sorted(repos)) or 'none yet'}. Import Repos"
            " adds one",
        )
    return names


def _targets(knob: Knob, said: Any, repos: set[str]) -> dict[str, list[str]]:
    if isinstance(said, str):
        found = {}
        for line in filter(None, (one.strip() for one in re.split(r"[\n;]", said))):
            if not (at := TARGET_LINE.fullmatch(line)):
                raise _wrong(knob, f"has a line that isn't a repo and its branches: {line!r}")
            found[at[1]] = at[2].split(",")
    elif isinstance(said, dict):
        found = {name: services.as_list(value) for name, value in said.items()}
    else:
        raise _wrong(knob, "should be a repo and its branches on each line")
    listed = {}
    for name, branches in found.items():
        if not all(isinstance(one, str) for one in branches):
            raise _wrong(knob, "should name branches")
        branches = list(dict.fromkeys(one.strip() for one in branches if one.strip()))
        if odd := [one for one in branches if not NAME.fullmatch(one) or one.startswith("-")]:
            raise _wrong(knob, f"can't hold {odd[0]!r}")
        if branches and name not in repos:
            raise _wrong(knob, f"can't name {name}: the repos are {', '.join(sorted(repos)) or 'none yet'}")
        if branches:
            listed[name] = branches
    return listed


def read(knob: Knob, said: Any, repos: set[str]) -> Any:
    """What a person typed, as the setting's value. None goes back to the standard value."""
    if isinstance(said, str):
        said = said.strip()
    if knob.kind == TARGETS:
        return _targets(knob, said or {}, repos)
    if said in ("", None, []):
        if knob.needed:
            raise _wrong(knob, "can't be empty")
        return [] if knob.kind in (NAMES, REPOS, BRANCHES, RANKING) else None
    if knob.kind in (COUNT, NUMBER):
        return _number(knob, said)
    if knob.kind == SWITCH:
        if not isinstance(said, bool):
            raise _wrong(knob, "should be on or off")
        return said
    if knob.kind in (NAMES, REPOS, BRANCHES, RANKING):
        return _names(knob, said, repos)
    if knob.kind == URL:
        if not isinstance(said, str) or (why := _url(said)):
            raise _wrong(knob, f"is wrong: {why if isinstance(said, str) else 'it should be an address'}")
        return said.rstrip("/")
    if knob.kind == PATH:
        if not isinstance(said, str) or not REPO_PATH.fullmatch(said):
            raise _wrong(knob, "should be a repo's path, such as team/tickets")
        return said
    if not isinstance(said, str) or (knob.choices and said not in knob.choices):
        raise _wrong(knob, f"should be one of {', '.join(knob.choices)}" if knob.choices else "should be a name")
    if not NAME.fullmatch(said.strip()):
        raise _wrong(knob, "should be one name, without spaces")
    return said.strip()


def _header(line: str) -> Place | None:
    """The table that a [header] line starts, or None. An [[array]] has a path nothing here asks for."""
    if not line.lstrip().startswith("["):
        return None
    try:
        found: Any = tomllib.loads(line)
    except tomllib.TOMLDecodeError:
        return None
    path = []
    while isinstance(found, dict) and found:
        name = next(iter(found))
        path.append(name)
        found = found[name]
    return (*path, "[]") if isinstance(found, list) else tuple(path)


def _end(lines: list[str], start: int) -> int:
    """The line after the setting that starts here, which a list can spread over several."""
    for end in range(start + 1, len(lines) + 1):
        try:
            tomllib.loads("\n".join(lines[start:end]))
            return end
        except tomllib.TOMLDecodeError:
            continue
    return start + 1


def _edit(text: str, path: Place, value: Any) -> str:
    """The file with one setting changed, added, or with None taken out."""
    *table, key = path
    lines, inside, last, place = text.splitlines(), not table, None, None
    at = 0
    while at < len(lines):
        header = _header(lines[at])
        if header is not None:
            inside = header == tuple(table)
            last = at if inside else last
            at += 1
            continue
        end = _end(lines, at) if lines[at].strip() and not lines[at].lstrip().startswith("#") else at + 1
        if inside and lines[at].strip():
            last = end - 1
            if _found(lines[at:end], key):
                place = (at, end)
        at = end
    new = [] if value is None else [f"{key_text(key)} = {value_text(value)}"]
    if place:
        _, mark, note = lines[place[1] - 1].rpartition(" #") if place[1] - place[0] == 1 else ("", "", "")
        if new and mark and '"' not in note and "'" not in note:
            new = [f"{new[0]}  # {note.strip()}"]
        lines[place[0] : place[1]] = new
    elif last is not None:
        lines[last + 1 : last + 1] = new
    elif new:
        lines += ["", f"[{'.'.join(map(key_text, table))}]", *new]
    return "\n".join(lines) + "\n"


def _found(lines: list[str], key: str) -> bool:
    try:
        return list(tomllib.loads("\n".join(lines))) == [key]
    except tomllib.TOMLDecodeError:
        return False


def _with(cfg: dict, path: Place, value: Any) -> dict:
    name, *rest = path
    inner = cfg.get(name) if rest else None
    if rest:
        value = _with(inner if isinstance(inner, dict) else {}, tuple(rest), value) or None
    if value is None:
        return {k: v for k, v in cfg.items() if k != name}
    return {**cfg, name: value}


def _bare(cfg: Any) -> Any:
    """Without empty tables, which mean nothing."""
    if not isinstance(cfg, dict):
        return cfg
    return {k: bare for k, v in cfg.items() if (bare := _bare(v)) != {}}


def edit_table(lines: list[str], key: str, value: Any) -> list[str]:
    """The lines of one table, without its header, with a setting changed, added, or with None taken out."""
    return _edit("\n".join(["_ = 0", *lines]), (key,), value).splitlines()[1:]


def replace(path: Path, before: str, text: str) -> None:
    """Put the new text of factory.toml in place in one step, and keep the file as it was beside it."""
    write_atomic(path.with_name(f"{path.name}.bak-board"), before)
    mode = path.stat().st_mode & 0o777
    write_atomic(path, text)
    path.chmod(mode)


def locked_settings(cfg: dict) -> set[str]:
    """The settings that only an edit of the file changes, from its one list: [locked] settings."""
    table = cfg.get("locked", {})
    listed = table.get("settings", []) if isinstance(table, dict) else None
    if not isinstance(listed, list) or not all(isinstance(one, str) for one in listed):
        raise Refused("[locked] settings in factory.toml should be a list of names")
    return set(listed)


def _refuse_locked(cfg: dict, changes: Mapping[Place, Any]) -> None:
    used = applied(cfg)
    fixed = locked_settings(used)
    kept = team.read(control_folder(cfg))
    teams, paths = team.fixed(cfg, kept), team.held(team.settings(cfg, kept), "code.projects") or {}
    for place, value in changes.items():
        name = ".".join(place)
        if place[:2] == ("code", "projects"):
            name = "code.projects" if place[2] in paths and "scope.repos" not in fixed else "scope.repos"
        elif place[:2] == ("code", "targets"):
            name = "code.targets"
        if name in fixed and _find(used, place) != value:
            title = KNOBS[name].title if name in KNOBS else name
            raise Refused(f"{title} is locked{' by your team' if name in teams else ''}, so it stays as it is")


def write(config: str | Path, changes: Mapping[Place, Any]) -> None:
    """Make these changes to factory.toml in one step, and keep the file as it was beside it."""
    if os.environ.get(FACTORY_RUN):
        raise SystemExit("only a person changes the factory's settings")
    path = Path(config).resolve()
    with locked(path.with_name(f"{path.name}.bak-lock")):
        text = before = path.read_text(encoding="utf-8")
        wanted = tomllib.loads(text)
        _refuse_locked(wanted, changes)
        for name, value in changes.items():
            text, wanted = _edit(text, name, value), _with(wanted, name, value)
        try:
            kept = _bare(tomllib.loads(text)) == _bare(wanted)
        except tomllib.TOMLDecodeError:
            kept = False
        if not kept:
            text = toml(wanted)
        replace(path, before, text)


def shown(knob: Knob, value: Any) -> str:
    if value in (None, "", [], {}):
        return "nothing"
    if knob.kind == TARGETS:
        return "; ".join(f"{name}: {', '.join(services.as_list(one))}" for name, one in value.items())
    if knob.kind == SWITCH:
        return "on" if value else "off"
    if isinstance(value, list):
        return ", ".join(map(str, value))
    return f"{knob.choices.get(str(value), value)} {knob.unit}".strip()


def command(config: str, asked: str, refusal: Callable[[str, dict[str, Any]], str] = lambda config, changes: "") -> str:
    """`asked` is JSON, {"supervisor.max_tickets": 7}. An empty value goes back to the standard one. `refusal` says
    why the changes can't work, after each was found to make sense by itself."""
    try:
        wanted = json.loads(asked)
    except ValueError:
        wanted = None
    if not isinstance(wanted, dict) or not wanted:
        raise SystemExit("that isn't a setting")
    if unknown := set(wanted) - set(KNOBS):
        raise SystemExit(f"that isn't a setting: {', '.join(sorted(unknown))}")
    cfg = tomllib.loads(Path(config).read_text(encoding="utf-8"))
    used = applied(cfg)
    full = with_standards(used)
    repos = {*services.projects(full), *(_find(full, ("scope", "repos")) or [])}
    try:
        typed, paths = dict(wanted), dict[str, str]()
        if "scope.repos" in typed:
            typed["scope.repos"], paths = with_paths(typed["scope.repos"])
        changes = {name: read(KNOBS[name], said, repos | set(paths)) for name, said in typed.items()}
        checked = {**changes, "scope.repos": wanted["scope.repos"]} if paths else changes
        if why := refusal(config, checked):
            raise SystemExit(why)
        places: dict[Place, Any] = {("code", "projects", name): path for name, path in paths.items()}
        places |= _dropped(cfg, changes, used) | {
            KNOBS[name].path: value for name, value in changes.items() if KNOBS[name].kind != TARGETS
        }
        if "code.targets" in changes:
            held, wanted_lists = used.get("code", {}).get("targets", {}), changes["code.targets"]
            for repo in {*held, *wanted_lists}:
                listed = wanted_lists.get(repo)
                if services.as_list(held.get(repo)) != listed:
                    places["code", "targets", repo] = listed[0] if listed and len(listed) == 1 else listed
        write(config, places)
    except Refused as e:
        raise SystemExit(str(e)) from e
    said = []
    for name in wanted:
        knob = KNOBS[name]
        value = changes.get(name)
        what = shown(knob, standard(knob) if value is None else value)
        said.append(f"{knob.title} was {shown(knob, now(used, knob)[0])} and is now {what}.")
    return " ".join(said)
