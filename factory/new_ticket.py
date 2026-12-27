"""Make a ticket the factory can take: labelled ready and assigned to its person."""

from collections.abc import Callable

from factory.tracker import ANY_REPO, READY, Scope, ServiceError, Tracker

TITLE_CHARS = 120
TEXT_CHARS = 20_000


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
    projects = sorted(scope.projects)
    key = tracker.create(repo if repo in projects else projects[0], title, f"{text}\n\nRepo: {repo or ANY_REPO}")
    made(key)
    try:
        tracker.add_label(key, READY)
        tracker.assign(key, scope.user)
        if asked.get("claim"):
            claim(key)
            return f"Made {key} and claimed it."
    except (SystemExit, ServiceError) as e:
        return f"Made {key}. But it isn't {'claimed' if asked.get('claim') else 'ready'} yet: {e}"
    return f"Made {key}. It is in Up Next."
