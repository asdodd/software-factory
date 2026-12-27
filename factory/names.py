"""What each ticket is called, whether it is claimed or done."""

from pathlib import Path

from factory.store import finished, read_watch, tracked


def names_of(state_dir: Path) -> dict[str, tuple[str, str]]:
    """{ticket: (title, url)}"""
    found = {}
    for key in tracked(state_dir):
        try:
            watch = read_watch(state_dir, key)
        except (OSError, ValueError):
            continue
        found[key] = watch.get("title", ""), watch.get("url", "")
    return found | {t["key"]: (t["title"], t["url"]) for t in finished(state_dir)}
