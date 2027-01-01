"""A team's shared settings, layered under factory.toml. This is the one place that says what applies.

What the team sets is locked: its value holds, whatever the person's own file says. The rest is the person's.
factory.team_look reads the team file and keeps the last good copy. This module only reads that copy.
"""

import copy
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from factory.store import team_path

MODELS = ("work", "review", "triage", "plan")
LOCKS = "locked.settings"
SHARED = (
    "code.kind",
    "code.url",
    "tickets.kind",
    "tickets.url",
    "tickets.issues",
    "tickets.project",
    "scope.repos",
    "scope.projects",
    "scope.reviewers",
    "code.projects",
    "code.branch_only",
    "code.targets",
    "code.mr_template",
    *(f"agent.{kind}.{step}" for kind in ("models", "efforts") for step in MODELS),
    "agent.choose.ranking",
)
TEAM, YOURS, LOCKED = "team", "yours", "locked"


def source(cfg: dict) -> dict[str, str] | None:
    """Where [team] says the file is: `file`, and for one in a git repo, `repo` and perhaps `branch`."""
    table = cfg.get("team")
    if not isinstance(table, dict):
        return None
    found = {key: table[key].strip() for key in ("file", "repo", "branch") if isinstance(table.get(key), str)}
    return found if found.get("file") else None


def read(control: str | Path) -> dict:
    try:
        kept = json.loads(team_path(control).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return kept if isinstance(kept, dict) else {}


def held(cfg: Any, name: str) -> Any:
    for part in name.split("."):
        cfg = cfg.get(part) if isinstance(cfg, dict) else None
    return cfg


def put(cfg: dict, name: str, value: Any) -> None:
    *tables, key = name.split(".")
    for part in tables:
        inner = cfg.get(part)
        cfg[part] = cfg = dict(inner) if isinstance(inner, dict) else {}
    cfg[key] = value


def settings(person: dict, kept: Mapping[str, Any]) -> dict:
    """The kept team settings, if they are of the file that `person` names now."""
    wanted = source(person)
    found = kept.get("settings") if wanted and kept.get("source") == wanted else None
    return found if isinstance(found, dict) else {}


def locks(team: dict) -> set[str]:
    """Each setting the team gives, and those it only names, which then stay as the person has them."""
    return {name for name in SHARED if held(team, name) is not None} | set(held(team, LOCKS) or [])


def _fitting(person: dict, team: dict) -> dict:
    """The team's settings without the address of a tool the person has replaced, so no token reaches another."""
    team = copy.deepcopy(team)
    for section, theirs in (("code", ("url",)), ("tickets", ("url", "issues", "project"))):
        named = f"{section}.kind"
        mine = None if named in locks(team) else held(person, named)
        was = held(team, named) or held(team, "code.kind")
        now = mine or held(team, named) or held(person, "code.kind") or held(team, "code.kind")
        if was and now != was:
            for key in theirs:
                team.get(section, {}).pop(key, None)
    return team


def fixed(person: dict, kept: Mapping[str, Any]) -> set[str]:
    """The settings the team decides, which this person can't change."""
    return locks(_fitting(person, settings(person, kept)))


def merged(person: dict, kept: Mapping[str, Any]) -> dict:
    team = settings(person, kept)
    if not team or not all(isinstance(person.get(name, {}), dict) for name in ("code", "tickets", "scope", "agent")):
        return person
    team = _fitting(person, team)
    cfg = dict(person)
    for name in SHARED:
        theirs = held(team, name)
        if theirs is not None:
            put(cfg, name, {**(held(person, name) or {}), **theirs} if name == "code.projects" else theirs)
    own = held(person, LOCKS) or []
    if isinstance(own, list):
        put(cfg, LOCKS, sorted({*own, *locks(team)}))
    return cfg


def origin(person: dict, kept: Mapping[str, Any], name: str) -> str:
    """Whose value of this setting applies: "team", "locked" by the person's own file, "yours", or "" when neither
    file gives it."""
    own = held(person, LOCKS)
    if name in fixed(person, kept):
        return TEAM
    if isinstance(own, list) and name in own:
        return LOCKED
    return YOURS if held(person, name) not in (None, {}) else ""
