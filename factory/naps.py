"""When this computer slept, and the factory with it: the clock moved on, and the time the computer ran didn't."""

import json
from pathlib import Path

from factory.store import naps_path, write_atomic

LEAST_SECONDS = 300
KEPT = 20


def read(state_dir: Path) -> list[list[float]]:
    """[[from, to], ...], the oldest first."""
    try:
        return json.loads(naps_path(state_dir).read_text())
    except (OSError, ValueError):
        return []


def slept(state_dir: Path, since: float, now: float) -> float:
    """How many of the seconds between these two times the computer slept."""
    return sum(max(0, min(end, now) - max(start, since)) for start, end in read(state_dir))


class Naps:
    def __init__(self) -> None:
        self.last: tuple[float, float] | None = None

    def look(self, state_dir: Path, now: float, ran: float) -> None:
        """`ran` is time.monotonic(), which stands still while a Mac or a Linux computer sleeps."""
        before, self.last = self.last, (now, ran)
        if before is None:
            return
        slept = now - before[0] - (ran - before[1])
        if slept >= LEAST_SECONDS:
            write_atomic(naps_path(state_dir), json.dumps([*read(state_dir), [now - slept, now]][-KEPT:]))
