"""Make a ticket the factory can take: labelled ready and assigned to its person."""

import re
from collections.abc import Callable

from factory.tracker import ANY_REPO, ON, READY, Scope, ServiceError, Tracker

TITLE_CHARS = 120
TEXT_CHARS = 20_000
COMPUTER = re.compile(r"[\w.-]{1,40}")


def make(
    asked: dict,
    tracker: Tracker,
    scope: Scope,
    claim: Callable[[str], object],
    made: Callable[[str], object] = lambda key: None,
) -> str:
    """`made` hears the key as soon as the tracker has the ticket."""
    title, text, repo = (str(asked.get(name) or "").strip() for name in ("title", "text", "repo"))
    title = " ".join(title.split())
    if not title or not text:
        raise SystemExit("a ticket needs a title and a description")
    if len(title) > TITLE_CHARS or len(text) > TEXT_CHARS:
        raise SystemExit(f"a title has at most {TITLE_CHARS} characters, and the text {TEXT_CHARS}")
    if repo and repo not in scope.repos:
        raise SystemExit(f"choose one of the repos in [scope], or none: {', '.join(sorted(scope.repos))}")
    computer = str(asked.get("on") or "").strip().lower()
    if computer and not COMPUTER.fullmatch(computer):
        raise SystemExit("a computer's name has only letters, digits, dots and dashes, and at most 40 of them")
    projects = sorted(scope.projects)
    key = tracker.create(repo if repo in projects else projects[0], title, f"{text}\n\nRepo: {repo or ANY_REPO}")
    made(key)
    try:
        if computer:
            tracker.add_label(key, f"{ON}{computer}")
        tracker.add_label(key, READY)
        tracker.assign(key, scope.user)
        if asked.get("claim"):
            claim(key)
            return f"Made {key} and claimed it."
    except (SystemExit, ServiceError) as e:
        return f"Made {key}. But it isn't {'claimed' if asked.get('claim') else 'ready'} yet: {e}"
    if computer and computer not in scope.computers:
        return f"Made {key}. It waits for the computer {computer}."
    return f"Made {key}. It is in Up Next."
