"""Bring the finished tickets and the event log of another factory into this one.

    python3 -B -m factory.history add <state folder or file>...            into this folder's factory
    python3 -B -m factory.history save <file.zip> [<state folder>...]      this factory's and those, to take along
    python3 -B -m factory.history share [--yes]                            mark those of before ai-complete with it

A factory shares what it finishes from now on by itself (factory/complete.py), but its event log only goes along here.

A state folder is another kit folder's `state/supervisor`. `add` only adds: a ticket or an event that is already here
stays as it is, so running it twice changes nothing. Tickets still being worked on, clones and logs stay behind.
"""

import argparse
import json
import sys
import tempfile
import time
import zipfile
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path

from factory import complete, services, setup
from factory.config import load_config
from factory.local import Local
from factory.remote import NotFound
from factory.store import MERGED, MERGED_OPEN, Finished, done_path, events_path, finished, write_atomic
from factory.tracker import COMPLETE, ServiceError, TicketGone, Tracker

BETWEEN_SECONDS = 1
"""Tools refuse many comments at once."""


def _events(state: Path) -> list[str]:
    path = events_path(state)
    return [line for line in path.read_text().splitlines() if line.strip()] if path.exists() else []


@contextmanager
def _state(source: Path) -> Iterator[Path]:
    """The state folder itself, or a saved file unpacked for a moment."""
    if source.is_dir():
        if not events_path(source).exists():
            raise SystemExit(f"{source} is no state folder: it has no {events_path(source).name}")
        yield source
        return
    if not zipfile.is_zipfile(source):
        raise SystemExit(f"{source} is neither a state folder nor a file that `save` made")
    with tempfile.TemporaryDirectory() as folder, zipfile.ZipFile(source) as packed:
        state = Path(folder)
        for name in packed.namelist():
            for path in (done_path(state, Path(name).stem), events_path(state)):
                if name == path.relative_to(state).as_posix():
                    write_atomic(path, packed.read(name).decode())
        yield state


def gather(sources: Sequence[Path]) -> tuple[dict[str, Finished], list[str]]:
    """Every finished ticket, the first source's where two have it, and the events in the order they happened."""
    tasks: dict[str, Finished] = {}
    lines: dict[str, float] = {}
    for source in sources:
        with _state(source) as state:
            tasks = {**{task["key"]: task for task in finished(state)}, **tasks}
            lines |= {line: float(json.loads(line)["at"]) for line in _events(state)}
    return tasks, sorted(lines, key=lines.__getitem__)


def add(state: Path, sources: Sequence[Path]) -> tuple[int, int]:
    """How many tickets and events were new. The log stays in order: its end says when each ticket last moved."""
    tasks, _ = gather(sources)
    had, before = {task["key"] for task in finished(state)}, _events(state)
    _, lines = gather([*([state] if before else []), *sources])
    new = [task for key, task in tasks.items() if key not in had]
    for task in new:
        write_atomic(done_path(state, task["key"]), json.dumps(task))
    if len(lines) > len(set(before)):
        write_atomic(events_path(state), "\n".join(lines) + "\n")
    return len(new), len(lines) - len(set(before))


def share(tracker: Tracker, state: Path, go: bool) -> list[str]:
    """Mark the merged tickets that aren't yet, for the person's other factories. Gives their keys."""
    told = []
    for task in finished(state):
        if task["reason"] not in (MERGED, MERGED_OPEN):
            continue
        try:
            ticket = tracker.get(task["key"])
            if COMPLETE in ticket.labels:
                continue
            if go:
                complete.tell(tracker, {**task, "reason": MERGED if ticket.closed else MERGED_OPEN})
                time.sleep(BETWEEN_SECONDS)
        except (TicketGone, ServiceError, NotFound) as e:
            print(f"{task['key']} was left out: {type(e).__name__} {e}")
            continue
        told.append(task["key"])
    return told


def save(file: Path, sources: Sequence[Path]) -> tuple[int, int]:
    tasks, lines = gather(sources)
    root = Path()
    with zipfile.ZipFile(file, "x", zipfile.ZIP_DEFLATED) as packed:
        packed.writestr(events_path(root).as_posix(), "\n".join(lines) + "\n")
        for key, task in tasks.items():
            packed.writestr(done_path(root, key).as_posix(), json.dumps(task))
    return len(tasks), len(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Bring another factory's finished tickets into this one.")
    parser.add_argument("--config", default="factory.toml")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("add", help="add them to this folder's factory")
    p.add_argument("sources", type=Path, nargs="+")
    p = sub.add_parser("save", help="write this factory's, and others', to one file")
    p.add_argument("file", type=Path)
    p.add_argument("sources", type=Path, nargs="*")
    p = sub.add_parser("share", help="mark the finished tickets in the ticket tool, for your other factories")
    p.add_argument("--yes", action="store_true", help="do it, and not only say what it would do")
    args = parser.parse_args(argv)
    local = Local(args.config)
    if args.cmd == "share":
        cfg = load_config(args.config)
        services.adopt_tokens(cfg, setup.env_file())
        told = share(services.make_tracker(cfg, cfg.get("scope", {}).get("user", "")), local.state, args.yes)
        print(f"{'Marked' if args.yes else 'Would mark'} {len(told)} tickets: {', '.join(told) or 'none'}.")
        if told and not args.yes:
            print("Each gets the label ai-complete and one comment. Add --yes to do it.")
        return 0
    if args.cmd == "save":
        if args.file.exists():
            raise SystemExit(f"{args.file} is already there")
        tickets, events = save(args.file, [local.state, *args.sources])
        print(f"Saved {tickets} finished tickets and {events} events to {args.file}.")
        return 0
    if local.pid("supervisor") or local.pid("board"):
        raise SystemExit("Stop the factory first: python3 -m factory stop")
    tickets, events = add(local.state, args.sources)
    print(f"Added {tickets} finished tickets and {events} events. What was here stays as it was.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
