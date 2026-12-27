"""What tickets learned about this kit, kept until the daily run opens one MR for it.

A lesson is one file under the state folder, so Clean Up of its ticket leaves it. factory.recurring_run does the
run, which has the key RECUR-lessons and keeps its record like a recurring task's. A lesson is marked as taken
only once that run's MR is open.
"""

import argparse
import json
import secrets
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, NotRequired, TypedDict

from factory import recurring, turns, version
from factory.config import load_config
from factory.store import lessons_dir, write_atomic

TASK = "lessons"
KEY = recurring.PREFIX + TASK
MOST_CHARS = 4000


class Lesson(TypedDict):
    id: str
    key: str
    at: float
    text: str
    mr: NotRequired[str]
    dropped: NotRequired[str]


def kit_name() -> str:
    home = version.hosted_at()
    return home[1].rsplit("/", 1)[-1] if home else version.KIT.name


def add(state: str | Path, ticket: str, text: str, now: float | None = None) -> Path:
    text = text.strip()[:MOST_CHARS]
    if not text:
        raise SystemExit("say what the lesson is")
    one = Lesson(id=secrets.token_hex(6), key=ticket, at=time.time() if now is None else now, text=text)
    path = lessons_dir(state) / f"{one['id']}.json"
    write_atomic(path, json.dumps(one) + "\n")
    return path


def waiting(state: str | Path) -> list[Lesson]:
    """The lessons no MR has taken yet, oldest first."""
    found = [json.loads(path.read_text()) for path in lessons_dir(state).glob("[!.]*.json")]
    new = [one for one in found if "mr" not in one and "dropped" not in one]
    return sorted(new, key=lambda one: (one["at"], one["id"]))


def take(state: str | Path, taken: list[Lesson], mr: str = "", dropped: str = "") -> None:
    for one in taken:
        done = Lesson(**one)
        if mr:
            done["mr"] = mr
        else:
            done["dropped"] = dropped
        write_atomic(lessons_dir(state) / f"{one['id']}.json", json.dumps(done) + "\n")


def next_run(state: str | Path, hours: int) -> float | None:
    """When the waiting lessons are due, or None when none wait or the runs are off.

    A lesson waits `hours` for others to join it, and two runs are at least that far apart.
    """
    found = waiting(state)
    if not found or not hours:
        return None
    run = recurring.read_run(state, TASK)
    return max(max(run.get("last", 0), found[0]["at"]) + hours * 3600, run.get("retry_at", 0))


def due(state: str | Path, hours: int, now: float) -> bool:
    at = next_run(state, hours)
    return at is not None and at <= now


def tend(
    state: str | Path,
    hours: int,
    halted: Callable[[list[str]], bool],
    launcher: Any,
    now: float | None = None,
) -> None:
    """Start the run when it is due and no ticket waits for an agent, and end one that a halt covers."""
    alive = recurring.running(state, TASK)
    if halted([kit_name()]):
        if alive:
            launcher.stop(KEY)
    elif not alive and due(state, hours, time.time() if now is None else now) and not turns.line(state, now):
        launcher.start(KEY)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Note what a ticket showed about this kit, for the daily run.")
    parser.add_argument("--config", default="factory.toml")
    sub = parser.add_subparsers(dest="cmd", required=True)
    new = sub.add_parser("add", help="write one lesson down")
    new.add_argument("--key", required=True, help="the ticket it comes from")
    new.add_argument("--file", required=True, help="the lesson; - reads it from standard input")
    args = parser.parse_args(argv)
    config = Path(args.config).resolve()
    if not config.exists():
        raise SystemExit(f"there is no {config}. Run this from the factory's folder, or pass --config.")
    state = config.parent / load_config(config)["supervisor"]["state_dir"]
    text = sys.stdin.read() if args.file == "-" else Path(args.file).read_text()
    print(f"Noted in {add(state, args.key, text)}. The daily run takes it from there.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
