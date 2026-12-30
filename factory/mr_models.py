"""Which model did which step, on the ticket's MRs. The factory keeps this section in each description itself.

What an agent or a person writes around it stays as it is, and a new description takes it over.
"""

import re
from pathlib import Path

from factory import choosing
from factory.store import read_record, read_watch, update_record
from factory.tracker import Tracker

TITLE = "Models by Step"
SECTION = re.compile(rf"^## {TITLE}\r?\n\s*\| Step \| Model \|\r?\n\|[-| ]+\|(?:\r?\n\|[^\r\n]*\|)*", re.MULTILINE)


def section(lines: list[str]) -> str:
    rows = [f"| {step} | {used} |" for step, _, used in (line.partition(": ") for line in lines)]
    return "\n".join([f"## {TITLE}", "", "| Step | Model |", "|---|---|", *rows])


def put(text: str, section: str) -> str:
    """The description with this section, in place of the one it had or at its end."""
    if had := SECTION.search(text):
        return text[: had.start()] + section + text[had.end() :]
    return f"{text.rstrip()}\n\n{section}\n" if text.strip() else f"{section}\n"


def carried(before: str, text: str) -> str:
    """A new description, with the section of the one it replaces."""
    had = SECTION.search(before)
    return put(text, had[0]) if had else text


def tell(state: str | Path, key: str, tracker: Tracker) -> None:
    """Say it on each open MR that doesn't yet. Nothing is asked while every one does. Raises when a service can't be
    asked."""
    record = read_record(state, key)
    lines = choosing.told(record.get("worked", []))
    said, told = "; ".join(lines), record.get("models_told", {})
    mrs = read_watch(state, key).get("mrs", {})
    if not lines or all(told.get(name) == said for name, mr in mrs.items() if mr.get("state") == "open"):
        return
    for mr in tracker.mrs(tracker.get(key)):
        name = str(mr)
        if mr.state != "open" or told.get(name) == said:
            continue
        before = tracker.description(mr)
        after = put(before, section(lines))
        if after != before:
            tracker.describe(mr, after)

        def keep(r: dict, name: str = name) -> None:
            r.setdefault("models_told", {})[name] = said

        update_record(state, key, keep)
