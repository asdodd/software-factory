"""The tickets a person lined up on Up Next: each is claimed, in that order, as soon as there is room for it."""

import json
from pathlib import Path

from factory.store import line_up_path, write_atomic


def read(control: Path) -> list[str]:
    """The tickets in line. A file that can't be read claims nothing."""
    try:
        found = json.loads(line_up_path(control).read_text())
    except (OSError, ValueError):
        return []
    return [key for key in found if isinstance(key, str)] if isinstance(found, list) else []


def _write(control: Path, keys: list[str]) -> None:
    write_atomic(line_up_path(control), json.dumps(keys) + "\n")


def add(control: Path, key: str) -> str:
    keys = read(control)
    if key not in keys:
        _write(control, [*keys, key])
    return f"{key} is in line. The factory claims it as soon as there is room."


def drop(control: Path, key: str) -> str:
    keys = read(control)
    if key in keys:
        _write(control, [one for one in keys if one != key])
    return f"{key} is not in line any more."


def keep(control: Path, listed: set[str]) -> None:
    """Forget the tickets that are claimed, closed or no longer ready, so that none starts by surprise later."""
    keys = read(control)
    if any(key not in listed for key in keys):
        _write(control, [key for key in keys if key in listed])
