"""Finished tickets, kept in the ticket tool, so that each of a person's factories lists all of them.

A merged ticket gets the label ai-complete and a comment with what the ticket itself doesn't say. A factory looks for
those of its person, and adds the ones it doesn't have. Which computers still hold a clone is left out: a ticket may
be public, and only that computer can clean up there.
"""

import re
import time

from factory.remote import timestamp
from factory.shared import FACTORY, Shared
from factory.store import MERGED, MERGED_OPEN, Finished, finished, tracked, write_done
from factory.tracker import CLAIMED, COMPLETE, Ticket, Tracker

DONE = f"{FACTORY} finished:"
LOOK_SECONDS = 600
AT_ONCE = 20
ROW = re.compile(r"^[-*] (.+?): (\S.*?)\s*$", re.MULTILINE)
STAYS_OPEN = f" The ticket stays open: a person closes it. To have the factory work on it again, take off {CLAIMED}."


def comment(task: Finished) -> str:
    rows = {
        "finished": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(task["at"])),
        "repos": ", ".join(task["repos"]),
        "branch": task["branch"],
        "models": "; ".join(task.get("models", [])),
        **task["mrs"],
    }
    listed = "\n".join(f"- {name}: {said}" for name, said in rows.items() if said)
    return f"{DONE} every MR is merged.{STAYS_OPEN if task['reason'] == MERGED_OPEN else ''}\n\n{listed}"


def tell(tracker: Tracker, task: Finished) -> None:
    tracker.add_label(task["key"], COMPLETE)
    tracker.comment(task["key"], comment(task))


def read(ticket: Ticket, comments: list[dict], user: str) -> Finished | None:
    """What the last such comment of this person says. Anybody else's is not believed."""
    said = [c for c in comments if c["author"] == user and c["text"].startswith(DONE)]
    if not said:
        return None
    rows = dict(ROW.findall(said[-1]["text"]))
    at, repos, branch, models = (rows.pop(name, "") for name in ("finished", "repos", "branch", "models"))
    try:
        ended = timestamp(at)
    except ValueError:
        ended = said[-1]["at"]
    task = Finished(
        key=ticket.key,
        at=ended,
        reason=MERGED if ticket.closed else MERGED_OPEN,
        url=ticket.url,
        title=ticket.title,
        priority=ticket.priority,
        rank=ticket.rank,
        repos=[name.strip() for name in repos.split(",") if name.strip()],
        branch=branch or f"ai/{ticket.key}",
        mrs={name: url for name, url in rows.items() if " MR " in name and url.startswith(("https://", "http://"))},
    )
    if models:
        task["models"] = models.split("; ")
    return task


class Finder:
    """Adds what the person's other factories finished. The first look goes through all of it, a few tickets each pass,
    and later ones only through the newest."""

    def __init__(self, shared: Shared):
        self.shared = shared
        self.next = 0.0
        self.every = True
        self.silent: set[str] = set()

    def look(self, now: float) -> None:
        scope = self.shared.scope
        if scope is None or scope.problem() or now < self.next:
            return
        self.next = now + LOOK_SECONDS
        have = {task["key"] for task in finished(self.shared.state)} | set(tracked(self.shared.state)) | self.silent
        found = self.shared.tracker.completed(scope.user, self.every)
        new = [t for t in found if t.project in scope.projects and t.key not in have]
        for ticket in new[:AT_ONCE]:
            if task := read(ticket, self.shared.tracker.comments(ticket.key), scope.user):
                write_done(self.shared.state, task)
            else:
                self.silent.add(ticket.key)
        self.every = len(new) > AT_ONCE
        if self.every:
            self.next = now
