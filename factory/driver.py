"""Who is driving a ticket: a person in their own conversation, or the factory's agent.

A record with no driver is the factory's. While a person drives, the runner
wakes nobody. Both sides write first and look second: the runner takes its awake
lock and then reads the driver, and take_back sets the driver before anyone
asks about the lock, so one of them always sees the other.
"""

import fcntl
import json
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import IO

from factory import inbox
from factory.store import awake_path, log_event, read_record, terminal_path, tracked, update_record

PERSON = "person"
FACTORY = "factory"
DRAFT = "DRAFT-"


def is_draft(key: str) -> bool:
    return key.startswith(DRAFT)


def person_drives(record: dict) -> bool:
    return record.get("driver") == PERSON


@contextmanager
def hold_awake(state_dir: str | Path, key: str, role: str) -> Iterator[None]:
    """Show that the ticket's agent is awake. The lock goes with the process, so a crash can't leave it behind."""
    path = awake_path(state_dir, key)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a+") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.truncate(0)
        f.write(json.dumps({"role": role, "since": time.time()}))
        f.flush()
        yield


def awake(state_dir: str | Path, key: str, wait: bool = False) -> dict | None:
    """The run in progress, as {role, since}, or None. With wait, returns once there is none."""
    try:
        f = open(awake_path(state_dir, key))
    except FileNotFoundError:
        return None
    with f:
        try:
            fcntl.flock(f, fcntl.LOCK_SH if wait else fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            try:
                return json.loads(f.read())
            except ValueError:
                return {"role": "work", "since": time.time()}
    return None


def take_hold(state_dir: str | Path, key: str) -> IO[str] | None:
    """Be the one terminal on this session, until the file is closed. None when another one is."""
    path = terminal_path(state_dir, key)
    path.parent.mkdir(parents=True, exist_ok=True)
    f = open(path, "a")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        f.close()
        return None
    return f


def held(state_dir: str | Path, key: str) -> bool:
    """Whether a person has this session open in a terminal."""
    if not terminal_path(state_dir, key).exists():
        return False
    mine = take_hold(state_dir, key)
    if mine:
        mine.close()
    return mine is None


def take_back(state_dir: str | Path, key: str) -> bool:
    """Make the person the driver. The next handover then needs their yes. False if they already were."""
    taken = False

    def change(record: dict) -> None:
        nonlocal taken
        taken = not person_drives(record)
        if taken:
            record.update(driver=PERSON, taken_back=True, heartbeat=time.time())
            run = awake(state_dir, key)
            queued = any(event["kind"] == "review" for _, event in inbox.pending(state_dir, key))
            if queued or (run and run["role"] == "review"):
                record["review_due"] = True
            for name in ("waiting", "restarts", "restarted", "halted"):
                record.pop(name, None)

    if not update_record(state_dir, key, change):
        raise SystemExit(f"{key} is not tracked")
    if taken:
        inbox.drop_own(state_dir, key)
        log_event(state_dir, "takeback", key)
    return taken


def find(state_dir: str | Path, session: str) -> str | None:
    """The ticket this conversation works on, even if the factory lost it and went on in another.

    A record that can't be read is passed over here; the supervisor reports it.
    """
    for key in tracked(state_dir):
        try:
            record = read_record(state_dir, key)
        except ValueError:
            continue
        if session in (record.get("chat"), record.get("sessions", {}).get("work")):
            return key
    return None
