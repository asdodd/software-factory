"""What was found for the settings factory.toml leaves out, as kept in found.json. factory/finding.py looks.

Only the names in APPLIED are used without asking. Settings suggests the others, and a person's click writes one
to factory.toml. What the file says always wins, and no token is kept.
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from factory.store import found_path, write_atomic

APPLIED = ("scope.people",)
"""Every other name is only suggested: it changes which tickets are taken, where MRs open, or what runs."""


@dataclass(frozen=True)
class Found:
    value: Any
    """None when it was never found."""
    source: str
    at: float
    tool: str = ""
    """The kind and address of the tool that said it. It no longer holds for another one."""
    failed: str = ""
    """Why the last try failed. The value is then the last one found."""


def kept_file(state_dir: str | Path) -> dict:
    try:
        kept = json.loads(found_path(state_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return kept if isinstance(kept, dict) else {}


def read(state_dir: str | Path) -> dict[str, Found]:
    try:
        return {name: Found(**one) for name, one in kept_file(state_dir).get("found", {}).items()}
    except (AttributeError, TypeError):
        return {}


def bots(state_dir: str | Path) -> dict[str, str]:
    """The accounts whose comments were skipped as a bot's, each with the tool that says so."""
    return kept_file(state_dir).get("bots", {})


def saw_bot(state_dir: str | Path, name: str, tool: str) -> None:
    kept = kept_file(state_dir)
    if kept.get("bots", {}).get(name) != tool:
        kept.setdefault("bots", {})[name] = tool
        write_atomic(found_path(state_dir), json.dumps(kept))


def tool_of(cfg: dict, section: str) -> str:
    code = cfg.get("code", {})
    mine = cfg.get(section, {})
    kind = mine.get("kind") or code.get("kind")
    url = mine.get("url") or (code.get("url") if kind == code.get("kind") else "")
    return f"{kind} {url or ''}"


def applied(cfg: dict, found: Mapping[str, Found]) -> dict:
    """The settings with what is used without asking put in where the file is silent."""
    people = found.get("scope.people")
    try:
        scope = cfg.get("scope", {})
        wanted = people and people.value and "people" not in scope and scope.get("user")
        if people and wanted and people.tool == tool_of(cfg, "code"):
            return {**cfg, "scope": {**scope, "people": people.value}}
    except (AttributeError, TypeError):
        pass
    return cfg
