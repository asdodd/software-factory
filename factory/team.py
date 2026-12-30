"""A team's shared settings, layered under factory.toml. This is the one place that says what applies.

The team's value holds unless the person has set their own, and for a setting the team locks it always holds.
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
    return set(held(team, LOCKS) or [])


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


def _given(cfg: dict) -> dict:
    """Without the empty branch lists, which a person writes to have a repo's default branch over the team's."""
    targets = held(cfg, "code.targets")
    if not source(cfg) or not isinstance(targets, dict) or [] not in targets.values():
        return cfg
    cfg = dict(cfg)
    put(cfg, "code.targets", {repo: branches for repo, branches in targets.items() if branches != []})
    return cfg


def merged(person: dict, kept: Mapping[str, Any]) -> dict:
    team = settings(person, kept)
    if not team or not all(isinstance(person.get(name, {}), dict) for name in ("code", "tickets", "scope", "agent")):
        return _given(person)
    team = _fitting(person, team)
    fixed = locks(team)
    cfg = dict(person)
    for name in SHARED:
        theirs, mine = held(team, name), held(person, name)
        if theirs is None:
            continue
        locked = name in fixed or (name == "code.projects" and "scope.repos" in fixed)
        if name == "code.projects":
            put(cfg, name, {**(mine or {}), **theirs} if locked else {**theirs, **(mine or {})})
        elif name == "code.targets":
            put(cfg, name, theirs if locked else {**theirs, **(mine or {})})
        elif locked or mine is None:
            put(cfg, name, theirs)
    own = held(person, LOCKS) or []
    if fixed and isinstance(own, list):
        put(cfg, LOCKS, sorted({*own, *fixed}))
    return _given(cfg)


def origin(person: dict, kept: Mapping[str, Any], name: str) -> str:
    """Whose value of this setting applies: "locked", "yours", "team", or "" when neither file gives it."""
    team = settings(person, kept)
    own = held(person, LOCKS)
    if name in locks(team) or (isinstance(own, list) and name in own):
        return LOCKED
    if held(person, name) not in (None, {}):
        return YOURS
    return TEAM if held(team, name) not in (None, {}) else ""
