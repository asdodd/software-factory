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

from factory import environments
from factory.config import DEFAULT_AGENT, DEFAULTS, derived, with_standards
from factory.hook import FACTORY_RUN
from factory.setup import NAME as REPO_NAME
from factory.setup import PATH as REPO_PATH
from factory.setup import TOKENS, Refused, _fits, _url, key_text, toml, value_text
from factory.store import locked, write_atomic
from factory.tracker import UNASSIGNED

COUNT, NUMBER, SWITCH, CHOICE, NAMES, REPOS, TEXT = "count", "number", "switch", "choice", "names", "repos", "text"
URL, PATH = "url", "path"
NAME = re.compile(r"[^\s,\"'\\]+")
Place = tuple[str, ...]
MOST = 1_000_000


@dataclass(frozen=True)
class Knob:
    """`low` is the least a number can be. A setting that is `needed` can't be emptied."""

    name: str
    title: str
    meaning: str
    kind: str = COUNT
    unit: str = ""
    low: float = 0
    choices: Mapping[str, str] = field(default_factory=dict)
    needed: bool = False

    @property
    def path(self) -> Place:
        return tuple(self.name.split("."))


CODE_TOOLS = {
    "": "Pick One",
    "github": "GitHub",
    "gitlab": "GitLab",
    "bitbucket": "Bitbucket Data Center",
    "bitbucket-cloud": "Bitbucket Cloud",
}
TICKET_TOOLS = {"": "Same as the Code", "jira": "Jira", "github": "GitHub", "gitlab": "GitLab"}
CLAIM = {"pick": "You pick them", "auto": "By itself, the most urgent first"}
MODE = {"mine": "Assigned to you", "mine+unassigned": "Assigned to you or to nobody", "any": "Assigned to anyone"}

GROUPS: tuple[tuple[str, tuple[Knob, ...]], ...] = (
    (
        "Your Tools",
        (
            Knob("code.kind", "Code Tool", "Where your code is.", CHOICE, choices=CODE_TOOLS),
            Knob(
                "code.url",
                "Code Address",
                "The web address of your code tool, such as https://gitlab.example.com. Leave it empty for "
                "GitHub and Bitbucket Cloud.",
                URL,
            ),
            Knob("tickets.kind", "Ticket Tool", "Where your tickets are.", CHOICE, choices=TICKET_TOOLS),
            Knob(
                "tickets.url",
                "Ticket Address",
                "The web address of your ticket tool, such as https://jira.example.com. Leave it empty if "
                "your tickets are in the code tool.",
                URL,
            ),
            Knob(
                "tickets.issues",
                "Ticket Repo",
                "Set this if one repo's issues hold every ticket, such as team/tickets. Leave it empty if "
                "each repo holds its own, or if you use Jira.",
                PATH,
            ),
            Knob(
                "scope.user",
                "You",
                "Your username in the ticket tool. Your full name won't work. It decides which tickets are "
                "yours and whose comments may approve a plan.",
                TEXT,
                needed=True,
            ),
            Knob(
                "scope.repos",
                "Repos",
                "The repos the factory works in, with commas between them. Add one by its path, such as "
                "team/portal, or as name=path. The path's last part becomes its short name. Import Repos at "
                "the top adds a whole group.",
                REPOS,
                needed=True,
            ),
            Knob(
                "scope.projects",
                "Projects",
                "The Jira projects to take tickets from, with commas between them. Use the part before the "
                "number, such as PROJ for PROJ-12.",
                NAMES,
                needed=True,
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
                "finishes sooner but uses up your model's limit faster and needs more memory. 3 is a lot for "
                "8 GB.",
                low=1,
            ),
            Knob(
                "supervisor.max_per_model",
                "Agents on One Model",
                "The most of those agents that may use the same model. Set it if one model has a low limit. 0"
                " means only Agents Working counts.",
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
                "supervisor.lesson_hours",
                "Lesson Runs",
                "How often one run gathers what tickets learned about the factory and opens one MR on this "
                "kit. Nothing runs without a new lesson. 0 turns it off.",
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
            Knob(
                "code.branch_only",
                "Branch Only",
                "Repos that aren't yours to open MRs in, such as a contractor's. The agent pushes a branch "
                "there and opens an MR only when you ask. Add them to Repos too.",
                REPOS,
            ),
        ),
    ),
    (
        "This Computer",
        (
            Knob(
                "scope.computers",
                "Other Names",
                "More names for this computer, such as docker for what it has. A ticket labelled ai-on:docker is only "
                "for computers with that name. A ticket without such a label can run on any.",
                NAMES,
            ),
            Knob(
                "scope.only_named",
                "Only Its Own Tickets",
                "When on, this computer takes only tickets whose label names it. The others then go to the rest of "
                "your computers.",
                SWITCH,
            ),
        ),
    ),
    (
        "People",
        (
            Knob(
                "scope.people",
                "Also You",
                "Other usernames that count as you, such as your username in the code tool. Their comments "
                "can approve plans and direct agents. Add only people you trust with that.",
                NAMES,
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
                "Builds",
                "The model that plans, builds and answers. Enter its exact ID, such as claude-opus-5-6. If "
                "empty, the agent's program picks.",
                TEXT,
            ),
            Knob(
                "agent.models.review",
                "Reviews",
                "The model that reviews the finished MR and comments on it. One that differs from Builds "
                "catches other mistakes. If empty, the agent's program picks.",
                TEXT,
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
            ),
            Knob(
                "environments.keep_days",
                "Keep Numbers For",
                "How far back Monitoring's charts and history can go. Older numbers are deleted.",
                unit="days",
                low=1,
            ),
        ),
    ),
)
KNOBS = {knob.name: knob for _, knobs in GROUPS for knob in knobs}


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


def _dropped(cfg: dict, changes: Mapping[str, Any]) -> dict[Place, None]:
    """What belonged to the tool that is being replaced. An address or a token of one tool must not reach another."""
    gone: dict[Place, None] = {}
    for section, stale in (("code", ("url",)), ("tickets", ("url", "issues", "project", "text_fields"))):
        name = f"{section}.kind"
        held = cfg.get(section, {})
        was = held.get("kind") or (cfg.get("code", {}).get("kind") if section == "tickets" else None)
        if name not in changes:
            continue
        kind = changes[name] or changes.get("code.kind", cfg.get("code", {}).get("kind"))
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
        "scope": {"mode": UNASSIGNED, "only_named": False},
        "environments": environments.settings({}),
    }
    return _find(every, knob.path)


def now(cfg: dict, knob: Knob) -> tuple[Any, bool]:
    """(its value, whether factory.toml sets it or what else is in it says it)"""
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
    if knob.kind == REPOS and (unknown := [one for one in names if one not in repos]):
        raise _wrong(
            knob,
            f"can't name {', '.join(unknown)}: the repos are {', '.join(sorted(repos)) or 'none yet'}. Import Repos"
            " adds one",
        )
    return names


def read(knob: Knob, said: Any, repos: set[str]) -> Any:
    """What a person typed, as the setting's value. None goes back to the standard value."""
    if isinstance(said, str):
        said = said.strip()
    if said in ("", None, []):
        if knob.needed:
            raise _wrong(knob, "can't be empty")
        return [] if knob.kind in (NAMES, REPOS) else None
    if knob.kind in (COUNT, NUMBER):
        return _number(knob, said)
    if knob.kind == SWITCH:
        if not isinstance(said, bool):
            raise _wrong(knob, "should be on or off")
        return said
    if knob.kind in (NAMES, REPOS):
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


def write(config: str | Path, changes: Mapping[Place, Any]) -> None:
    """Make these changes to factory.toml in one step, and keep the file as it was beside it."""
    if os.environ.get(FACTORY_RUN):
        raise SystemExit("only a person changes the factory's settings")
    path = Path(config).resolve()
    with locked(path.with_name(f"{path.name}.bak-lock")):
        text = before = path.read_text(encoding="utf-8")
        wanted = tomllib.loads(text)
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
    if value in (None, "", []):
        return "nothing"
    if knob.kind == SWITCH:
        return "on" if value else "off"
    if isinstance(value, list):
        return ", ".join(map(str, value))
    return f"{knob.choices.get(str(value), value)} {knob.unit}".strip()


def command(config: str, asked: str, refusal: Callable[[str, dict[str, Any]], str] = lambda config, changes: "") -> str:
    """`asked` is JSON, {"supervisor.max_tickets": 7}. An empty value goes back to the standard one. `refusal` says
    why the changes can't work, after each was found to make sense by itself."""
    from factory import services

    try:
        wanted = json.loads(asked)
    except ValueError:
        wanted = None
    if not isinstance(wanted, dict) or not wanted:
        raise SystemExit("that isn't a setting")
    if unknown := set(wanted) - set(KNOBS):
        raise SystemExit(f"that isn't a setting: {', '.join(sorted(unknown))}")
    cfg = tomllib.loads(Path(config).read_text(encoding="utf-8"))
    full = with_standards(cfg)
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
        places |= _dropped(cfg, changes) | {KNOBS[name].path: value for name, value in changes.items()}
        write(config, places)
    except Refused as e:
        raise SystemExit(str(e)) from e
    said = []
    for name, value in changes.items():
        knob = KNOBS[name]
        what = shown(knob, standard(knob) if value is None else value)
        said.append(f"{knob.title} was {shown(knob, now(cfg, knob)[0])} and is now {what}.")
    return " ".join(said)
