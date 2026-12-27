"""The last update that didn't come up, so that the board says why and the same version isn't tried again."""

import json
from dataclasses import asdict, dataclass
from pathlib import Path

from factory.store import went_back_path, write_atomic
from factory.version import KIT, head

TITLE = "An update didn't come up"


@dataclass(frozen=True)
class WentBack:
    bad: str
    before: str
    why: str
    back: bool

    @property
    def runs(self) -> str:
        return self.before if self.back else self.bad

    def said(self) -> str:
        then = (
            f"The version before it, {self.before[:8]}, runs again"
            if self.back
            else "It couldn't go back, so that version still runs"
        )
        return f"{TITLE}: in {self.bad[:8]} {self.why}. {then}."


def read(state_dir: Path) -> WentBack | None:
    try:
        found = WentBack(**json.loads(went_back_path(state_dir).read_text()))
    except (OSError, ValueError, TypeError):
        return None
    return found if all(isinstance(one, str) for one in (found.bad, found.before, found.why)) else None


def write(state_dir: Path, found: WentBack) -> None:
    write_atomic(went_back_path(state_dir), json.dumps(asdict(found)))


def forget(state_dir: Path) -> None:
    went_back_path(state_dir).unlink(missing_ok=True)


def current(state_dir: Path, kit: Path = KIT) -> WentBack | None:
    """The record, while the version it left running is still the one in the folder."""
    found = read(state_dir)
    return found if found and found.runs == head(kit) else None
