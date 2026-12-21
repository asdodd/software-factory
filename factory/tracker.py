"""Ticket trackers the supervisor can read and label. `file` is the simulator."""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

READY = "ai-ready"
CLAIMED = "ai-claimed"
STATUS_PREFIX = "ai-task::"


@dataclass(frozen=True)
class Ticket:
    key: str
    repo: str
    labels: frozenset[str]
    closed: bool
    merged: bool

    @property
    def has_status(self) -> bool:
        return any(label.startswith(STATUS_PREFIX) for label in self.labels)


class Tracker(Protocol):
    def ready(self) -> list[Ticket]: ...
    def get(self, key: str) -> Ticket: ...
    def add_label(self, key: str, label: str) -> None: ...
    def remove_label(self, key: str, label: str) -> None: ...
    def comment(self, key: str, text: str) -> None: ...


class FileTracker:
    """Tickets in one JSON file: {"tickets": {KEY: {repo, labels, closed, merged, comments}}}."""

    def __init__(self, path: str | Path):
        self.path = Path(path)

    def _load(self) -> dict:
        return json.loads(self.path.read_text())

    def _save(self, data: dict) -> None:
        self.path.write_text(json.dumps(data, indent=2) + "\n")

    def _ticket(self, key: str, raw: dict) -> Ticket:
        return Ticket(
            key=key,
            repo=raw.get("repo", ""),
            labels=frozenset(raw.get("labels", [])),
            closed=bool(raw.get("closed", False)),
            merged=bool(raw.get("merged", False)),
        )

    def ready(self) -> list[Ticket]:
        tickets = [self._ticket(k, v) for k, v in sorted(self._load()["tickets"].items())]
        return [t for t in tickets if READY in t.labels and not t.closed]

    def get(self, key: str) -> Ticket:
        return self._ticket(key, self._load()["tickets"][key])

    def add_label(self, key: str, label: str) -> None:
        data = self._load()
        labels = data["tickets"][key].setdefault("labels", [])
        if label.startswith(STATUS_PREFIX):
            labels[:] = [x for x in labels if not x.startswith(STATUS_PREFIX)]
        if label not in labels:
            labels.append(label)
        self._save(data)

    def remove_label(self, key: str, label: str) -> None:
        data = self._load()
        labels = data["tickets"][key].setdefault("labels", [])
        labels[:] = [x for x in labels if x != label]
        self._save(data)

    def comment(self, key: str, text: str) -> None:
        data = self._load()
        data["tickets"][key].setdefault("comments", []).append(text)
        self._save(data)


TRACKERS = {"file": lambda cfg: FileTracker(cfg["path"])}


def make_tracker(cfg: dict) -> Tracker:
    return TRACKERS[cfg["kind"]](cfg)
