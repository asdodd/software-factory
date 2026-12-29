"""Which things on the board's pages a person has not read yet.

A page's things are `{row: {part: version}}`. A row is unread while one of its parts is new, has a version that
wasn't there when it was read, or a `Rising` one that has risen since. A part that leaves the page is forgotten, so
that it is new when it comes back.
What is read is kept in the control folder.
"""

import json
from collections.abc import Mapping
from pathlib import Path

from factory import recurring
from factory.board_tab import Rising, Things
from factory.store import Listing, Part, locked, unread_path, write_atomic


def suggestions_waiting(state: str | Path) -> Things:
    """The Recurring Tasks page's things: what waits for a person there."""
    return {
        one["id"]: {one["id"]: f"{one.get('branch', '')} {one.get('error', '')} {sorted(one.get('tickets', {}))}"}
        for one in recurring.items(state)
        if one["state"] == "new"
    }


def _read(control: str | Path) -> dict[str, Listing]:
    try:
        found = json.loads(unread_path(control).read_text())
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def _part(was: Part | None, version: str | Rising, first: bool) -> Part:
    """A read `Rising` one keeps the value it was read at, so that small rises add up."""
    if not isinstance(version, Rising):
        return Part(v=version, read=first or bool(was and was["v"] == version and was["read"]))
    if was and was["read"] and isinstance(was["v"], list) and version.value <= was["v"][0] + version.step:
        return was
    return Part(v=list(version), read=first)


def _unread(page: Listing) -> list[str]:
    return [row for row, parts in page["rows"].items() if not all(page["parts"][part]["read"] for part in parts)]


def look(control: str | Path, found: Mapping[str, Things | None]) -> dict[str, list[str]]:
    """{page: its unread rows}. A page seen for the first time counts as read. None is a page that can't tell now."""
    path = unread_path(control)
    with locked(path.with_suffix(".lock")):
        kept = _read(control)
        before = json.dumps(kept, sort_keys=True)
        for name, rows in found.items():
            if rows is None:
                continue
            first = name not in kept
            was: dict[str, Part] = {} if first else kept[name]["parts"]
            parts: dict[str, Part] = {}
            for row in rows.values():
                for part, version in row.items():
                    parts[part] = _part(was.get(part), version, first)
            kept[name] = Listing(rows={row: list(of) for row, of in rows.items()}, parts=parts)
        if json.dumps(kept, sort_keys=True) != before:
            write_atomic(path, json.dumps(kept) + "\n")
    return {name: _unread(kept[name]) for name, rows in found.items() if rows is not None}


def command(control: str | Path, asked: dict) -> str:
    """Mark rows of a page read, or unread: {"page": "todos", "rows": [...], "read": true}."""
    name, rows, read = str(asked.get("page")), asked.get("rows"), asked.get("read")
    if not isinstance(rows, list) or not isinstance(read, bool):
        raise SystemExit("give the rows, and whether they are read")
    path = unread_path(control)
    with locked(path.with_suffix(".lock")):
        kept = _read(control)
        page = kept.get(name)
        if page is None:
            raise SystemExit(f"nothing is listed on {name}")
        for row in rows:
            for part in page["rows"].get(str(row), []):
                page["parts"][part]["read"] = read
        write_atomic(path, json.dumps(kept) + "\n")
    return "Marked read." if read else "Marked unread."
