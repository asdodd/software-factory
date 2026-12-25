"""A ticket's inbox: events waiting for its agent, one JSON file each."""

import json
import os
import shutil
import time
from pathlib import Path

from factory.store import inbox_dir

OWN = ("start", "continue", "review", "findings", "review_changes", "cleanup")


def enqueue(
    state_dir: str | Path,
    key: str,
    kind: str,
    text: str,
    at: float | None = None,
    author: str = "factory",
    from_person: bool = False,
    **extra: object,
) -> None:
    d = inbox_dir(state_dir, key)
    d.mkdir(parents=True, exist_ok=True)
    received = time.time()
    at = received if at is None else at
    name = f"{at:020.6f}-{os.getpid()}-{time.monotonic_ns()}.json"
    tmp = d / f".{name}"
    tmp.write_text(
        json.dumps({
            "at": at,
            "received": received,
            "kind": kind,
            "author": author,
            "from_person": from_person,
            "text": text,
            **extra,
        })
        + "\n"
    )
    tmp.rename(d / name)


def pending(state_dir: str | Path, key: str) -> list[tuple[Path, dict]]:
    d = inbox_dir(state_dir, key)
    if not d.exists():
        return []
    found = []
    for path in sorted(d.glob("[!.]*.json")):
        try:
            found.append((path, json.loads(path.read_text())))
        except ValueError as e:
            raise ValueError(f"{path} is damaged: {e}") from e
    return found


def ack(paths: list[Path]) -> None:
    for p in paths:
        p.unlink(missing_ok=True)


def drop_own(state_dir: str | Path, key: str) -> None:
    """Drop the events the factory sent itself. A change of driver makes them stale."""
    ack([path for path, event in pending(state_dir, key) if event["kind"] in OWN])


def drop(state_dir: str | Path, key: str) -> None:
    shutil.rmtree(inbox_dir(state_dir, key), ignore_errors=True)
