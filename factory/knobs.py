"""The settings a person can change on the board, and how one is changed in factory.toml.

Only what is listed here can be changed. Commands, addresses and the names of tokens stay out: `python3 -m factory
setup` asks for those. A change touches only its own lines, so comments and order stay as they are.
"""

import json
import os
import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from factory import environments
from factory.agent import DEFAULT_AGENT
from factory.config import DEFAULTS
from factory.hook import FACTORY_RUN
from factory.setup import Refused, key_text, toml, value_text
from factory.store import locked, write_atomic

COUNT, NUMBER, SWITCH, CHOICE, NAMES, REPOS, TEXT = "count", "number", "switch", "choice", "names", "repos", "text"
NAME = re.compile(r"[^\s,\"'\\]+")
Place = tuple[str, ...]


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


CLAIM = {"pick": "You pick them", "auto": "By itself, the most urgent first"}
MODE = {"mine": "Assigned to you", "mine+unassigned": "Assigned to you or to nobody", "any": "Assigned to anyone"}

GROUPS: tuple[tuple[str, tuple[Knob, ...]], ...] = (
    (
        "How Much at Once",
        (
            Knob("supervisor.max_tickets", "Claimed Tickets", "The most the factory holds at a time.", low=1),
            Knob("supervisor.max_agents", "Agents Working", "The most that work at the same time.", low=1),
            Knob("supervisor.max_per_model", "Agents on One Model", "0 is no limit of its own."),
        ),
    ),
    (
        "Which Tickets",
        (
            Knob("supervisor.claim", "Claiming", "How a ready ticket gets its agent.", CHOICE, choices=CLAIM),
            Knob("supervisor.finish_merged", "Finish Merged", "End the agent and clean up after the merge.", SWITCH),
            Knob("scope.mode", "Tickets", "Whose ready tickets are listed in Up Next.", CHOICE, choices=MODE),
            Knob("scope.projects", "Projects", "Where tickets come from.", NAMES, needed=True),
            Knob("scope.repos", "Repos", "The factory works only in these.", REPOS, needed=True),
            Knob("code.branch_only", "Branch Only", "Repos that get a branch, and an MR only when you ask.", REPOS),
        ),
    ),
    (
        "People",
        (
            Knob("scope.user", "You", "Your name in the ticket tool.", TEXT, needed=True),
            Knob(
                "scope.people", "Also You", "Other names whose comments may approve, such as your code tool's.", NAMES
            ),
            Knob("scope.ignore", "Bots", "Names whose comments wake no agent.", NAMES),
        ),
    ),
    (
        "Models",
        (
            Knob("agent.models.work", "Builds", "The model that works on a ticket. Empty is the agent's own.", TEXT),
            Knob("agent.models.review", "Reviews", "The model that reads the finished MR.", TEXT),
            Knob("agent.max_reviews", "Reviews of One MR", "Another one runs only after a major change."),
        ),
    ),
    (
        "Waiting",
        (
            Knob(
                "agent.quiet_minutes", "Hold News For", "Until it is quiet this long. You aren't held.", NUMBER, "min"
            ),
            Knob("agent.max_hold_minutes", "Hold News at Most", "Then the agent gets it anyway.", NUMBER, "min"),
            Knob("supervisor.look_seconds", "Quick Look", "How often it looks for news.", NUMBER, "sec", 5),
            Knob("supervisor.idle_look_seconds", "Look When Idle", "While no ticket is claimed.", NUMBER, "sec", 5),
            Knob("supervisor.poll_minutes", "Full Look", "How often all of a ticket is read again.", NUMBER, "min"),
            Knob("supervisor.conflict_minutes", "Conflicts", "How often MRs are checked for them.", NUMBER, "min"),
        ),
    ),
    (
        "When Something Goes Wrong",
        (
            Knob("agent.wake_timeout_minutes", "Longest Run", "A run that takes longer is ended.", NUMBER, "min", 1),
            Knob("supervisor.lease_minutes", "Silent Agent", "After this long it is restarted.", NUMBER, "min", 2),
            Knob("supervisor.max_failures", "Failed Runs", "After this many in a row it asks you.", low=1),
            Knob("supervisor.max_restarts", "Restarts", "After this many of a silent agent it asks you."),
            Knob("agent.max_auto_wakes", "Runs Without You", "After this many it stops and asks.", low=1),
        ),
    ),
    (
        "Environments",
        (
            Knob(
                "environments.every_minutes", "Check Every", "How often your environments are read.", NUMBER, "min", 1
            ),
            Knob("environments.keep_days", "Keep Numbers For", "Older ones are deleted.", unit="days", low=1),
        ),
    ),
)
KNOBS = {knob.name: knob for _, knobs in GROUPS for knob in knobs}


def _find(cfg: Any, path: Place) -> Any:
    for part in path:
        cfg = cfg.get(part) if isinstance(cfg, dict) else None
    return cfg


def standard(knob: Knob) -> Any:
    """What holds when factory.toml doesn't say."""
    every = {
        "supervisor": DEFAULTS,
        "agent": DEFAULT_AGENT,
        "scope": {"mode": "mine"},
        "environments": environments.settings({}),
    }
    return _find(every, knob.path)


def now(cfg: dict, knob: Knob) -> tuple[Any, bool]:
    """(its value, whether factory.toml sets it)"""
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
    if (knob.kind == COUNT and not whole) or not knob.low <= value <= 1_000_000:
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
        raise _wrong(knob, f"can't name {', '.join(unknown)}: the repos are {', '.join(sorted(repos)) or 'none yet'}")
    return names


def read(knob: Knob, said: Any, repos: set[str]) -> Any:
    """What a person typed, as the setting's value. None goes back to the standard value."""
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
        write_atomic(path.with_name(f"{path.name}.bak-board"), before)
        mode = path.stat().st_mode & 0o777
        write_atomic(path, text)
        path.chmod(mode)


def shown(knob: Knob, value: Any) -> str:
    if value in (None, "", []):
        return "nothing"
    if knob.kind == SWITCH:
        return "on" if value else "off"
    if isinstance(value, list):
        return ", ".join(map(str, value))
    return f"{knob.choices.get(str(value), value)} {knob.unit}".strip()


def command(config: str, asked: str) -> str:
    """`asked` is JSON, {"supervisor.max_tickets": 7}. An empty value goes back to the standard one."""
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
    repos = {*services.projects(cfg), *(_find(cfg, ("scope", "repos")) or [])}
    try:
        changes = {name: read(KNOBS[name], said, repos) for name, said in wanted.items()}
        write(config, {KNOBS[name].path: value for name, value in changes.items()})
    except Refused as e:
        raise SystemExit(str(e)) from e
    said = []
    for name, value in changes.items():
        knob = KNOBS[name]
        what = shown(knob, standard(knob) if value is None else value)
        said.append(f"{knob.title} was {shown(knob, now(cfg, knob)[0])} and is now {what}.")
    return " ".join(said)
