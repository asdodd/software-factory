"""Whose turn it is when an agent is free.

At most max_agents agents are awake at once, and at most max_per_model of them on
one model. Each is a lock file, so a crash frees it. Tickets that want an agent
stand in line in their own records: those with an open MR first, then by the
ticket's priority, then by who has waited longest. A ticket whose model is full
lets the ones behind it pass.
"""

import fcntl
import time
from contextlib import suppress
from pathlib import Path
from typing import IO

from factory.driver import person_drives
from factory.store import freed_path, read_record, read_watch, slots_dir, tracked, turn_lock, update_record
from factory.tracker import UNRANKED

ALIVE_SECONDS = 300


def _free(folder: Path, count: int) -> list[IO]:
    """Every free lock file of these, taken."""
    folder.mkdir(parents=True, exist_ok=True)
    found: list[IO] = []
    for i in range(count):
        f = open(folder / f"{i}.lock", "w")
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            found.append(f)
        except BlockingIOError:
            f.close()
    return found


def taken(state_dir: str | Path) -> int:
    """How many agents are awake now, whatever max_agents was when they started."""
    folder = slots_dir(state_dir)
    if not folder.is_dir():
        return 0
    awake = 0
    with turn_lock(state_dir):
        for path in folder.glob("[0-9]*.lock"):
            with path.open() as f:
                try:
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    awake += 1
    return awake


class Turn:
    """An agent's place among those awake, held until the block ends."""

    def __init__(self, held: list[IO], freed: Path):
        self.held, self.freed = held, freed

    def __enter__(self) -> "Turn":
        return self

    def __exit__(self, *_: object) -> None:
        for f in self.held:
            f.close()
        self.freed.touch()


def line(state_dir: str | Path, now: float | None = None) -> list[tuple[str, str]]:
    """(ticket, the model it wants), next one first. One that can't go on now is left out."""
    now = time.time() if now is None else now
    found = []
    for key in tracked(state_dir):
        with suppress(OSError, ValueError):
            record = read_record(state_dir, key)
            held = person_drives(record) or record.get("halted") or record.get("stopped")
            if "queued" in record and not held and now - record.get("heartbeat", 0) < ALIVE_SECONDS:
                rank = read_watch(state_dir, key).get("rank", UNRANKED)
                found.append((record.get("mrs") != "open", rank, record["queued"], key, record.get("wants", "")))
    return [(key, model) for *_, key, model in sorted(found)]


def leave(state_dir: str | Path, key: str) -> None:
    if "queued" in read_record(state_dir, key):
        update_record(state_dir, key, lambda r: [r.pop(name, None) for name in ("queued", "wants")])


def spare(state_dir: str | Path, model: str, max_agents: int, max_per_model: int) -> Turn | None:
    """A turn for work no ticket waits on: only while nobody stands in line."""
    with turn_lock(state_dir):
        if line(state_dir):
            return None
        agents = _free(slots_dir(state_dir), max_agents)
        models = _free(slots_dir(state_dir, model), max_per_model or max_agents) if agents else []
        held = [agents.pop(), models.pop()] if agents and models else []
        for f in [*agents, *models]:
            f.close()
    return Turn(held, freed_path(state_dir)) if held else None


def take(state_dir: str | Path, key: str, model: str, max_agents: int, max_per_model: int) -> Turn | None:
    """A turn for this ticket, or None while it has to wait in line."""
    record = read_record(state_dir, key)
    if "queued" not in record or record.get("wants") != model:
        now = time.time()
        update_record(state_dir, key, lambda r: r.update(queued=r.get("queued", now), wants=model, heartbeat=now))
    with turn_lock(state_dir):
        agents, models, held = _free(slots_dir(state_dir), max_agents), {}, []
        try:
            for other, wanted in line(state_dir):
                if wanted not in models:
                    models[wanted] = _free(slots_dir(state_dir, wanted), max_per_model or max_agents)
                if agents and models[wanted]:
                    pair = [agents.pop(), models[wanted].pop()]
                    if other == key:
                        leave(state_dir, key)
                        return Turn(pair, freed_path(state_dir))
                    held += pair
        finally:
            for f in [*held, *agents, *(f for free in models.values() for f in free)]:
                f.close()
    return None
