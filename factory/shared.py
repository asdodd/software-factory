"""What every part of the supervisor works with: the tracker, the state, and the errors of this pass."""

from dataclasses import dataclass
from pathlib import Path

from factory.store import Halt, Problem, read_halt, read_record, tracked
from factory.tracker import Scope, Tracker

FACTORY = "[factory]"


@dataclass(frozen=True)
class Action:
    kind: str
    key: str
    reason: str
    topic: str = ""

    def __str__(self) -> str:
        return f"{self.kind} {self.key}: {self.reason}"


class Shared:
    def __init__(self, tracker: Tracker, state_dir: str | Path, control_dir: str | Path | None, scope: Scope | None):
        self.tracker = tracker
        self.state = Path(state_dir)
        self.control = Path(control_dir or state_dir)
        self.scope = scope
        self.errors: list[str] = []
        self.problems: list[Problem] = []

    def halt(self) -> Halt:
        return read_halt(self.control)

    def running(self) -> dict[str, dict]:
        """Every tracked ticket's record. One that can't be read is left out, and reported."""
        return self.records()[0]

    def records(self) -> tuple[dict[str, dict], list[str]]:
        """(the records, the tickets whose record can't be read)"""
        records, damaged = {}, []
        for key in tracked(self.state):
            try:
                records[key] = read_record(self.state, key)
            except (OSError, ValueError) as e:
                self.error(f"reading {key}", e, key)
                damaged.append(key)
        return {key: record for key, record in records.items() if record}, damaged

    def error(self, what: str, error: Exception, key: str = "") -> str:
        text = f"{what}: {type(error).__name__}: {error}"
        if text not in self.errors:
            self.errors.append(text)
            short = getattr(error, "short", f"{what[:1].upper()}{what[1:]} failed ({type(error).__name__})")
            self.problems.append(Problem(key=key, text=short, service=getattr(error, "service", ""), since=0))
        return text
