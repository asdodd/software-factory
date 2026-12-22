"""Ticket trackers the supervisor can read and label. `file` is the simulator."""

import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

READY = "ai-ready"
CLAIMED = "ai-claimed"
STATUS_PREFIX = "ai-task::"
MODES = ("mine", "mine+unassigned", "any")


@dataclass(frozen=True)
class Ticket:
    key: str
    repos: tuple[str, ...]
    labels: frozenset[str]
    closed: bool
    merged: bool
    assignee: str | None = None

    @property
    def project(self) -> str:
        return self.key.rsplit("-", 1)[0]

    @property
    def has_status(self) -> bool:
        return any(label.startswith(STATUS_PREFIX) for label in self.labels)


@dataclass(frozen=True)
class Scope:
    mode: str
    user: str
    projects: frozenset[str]
    repos: frozenset[str]

    @classmethod
    def from_config(cls, cfg: dict | None) -> "Scope":
        cfg = cfg or {}
        return cls(cfg.get("mode", "mine"), cfg.get("user", ""),
                   frozenset(cfg.get("projects", [])), frozenset(cfg.get("repos", [])))

    def problem(self) -> str | None:
        if self.mode not in MODES:
            return f"scope mode must be one of {', '.join(MODES)}"
        if not self.user or not self.projects or not self.repos:
            return "scope needs user, projects and repos; starting nothing"
        return None

    def admits(self, ticket: Ticket) -> bool:
        if ticket.project not in self.projects:
            return False
        if not ticket.repos or not set(ticket.repos) <= self.repos:
            return False
        if self.mode == "mine":
            return ticket.assignee == self.user
        if self.mode == "mine+unassigned":
            return ticket.assignee in (self.user, None)
        return True


class Tracker(Protocol):
    def ready(self, scope: Scope) -> list[Ticket]: ...
    def get(self, key: str) -> Ticket: ...
    def add_label(self, key: str, label: str) -> None: ...
    def remove_label(self, key: str, label: str) -> None: ...
    def assign(self, key: str, user: str) -> None: ...
    def comment(self, key: str, text: str) -> None: ...
    def comments(self, key: str) -> list[dict]: ...
    def has_ai_work(self, key: str) -> bool: ...
    def changes(self, key: str, since: float) -> list[dict]: ...


class FileTracker:
    """Tickets in one JSON file, written as `user`.

    {"tickets": {KEY: {repos (or one repo), labels, assignee, closed, merged, ai_branch,
    comments: [{at, author, text}], events: [{at, kind, author, text}]}}}
    """

    def __init__(self, path: str | Path, user: str = ""):
        self.path = Path(path)
        self.user = user

    def _load(self) -> dict:
        return json.loads(self.path.read_text())

    def _save(self, data: dict) -> None:
        self.path.write_text(json.dumps(data, indent=2) + "\n")

    def _ticket(self, key: str, raw: dict) -> Ticket:
        return Ticket(
            key=key,
            repos=tuple(raw.get("repos") or ([raw["repo"]] if raw.get("repo") else [])),
            labels=frozenset(raw.get("labels", [])),
            closed=bool(raw.get("closed", False)),
            merged=bool(raw.get("merged", False)),
            assignee=raw.get("assignee"),
        )

    def ready(self, scope: Scope) -> list[Ticket]:
        tickets = [self._ticket(k, v) for k, v in sorted(self._load()["tickets"].items())]
        return [t for t in tickets if READY in t.labels and not t.closed and scope.admits(t)]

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

    def assign(self, key: str, user: str) -> None:
        data = self._load()
        data["tickets"][key]["assignee"] = user
        self._save(data)

    def comment(self, key: str, text: str) -> None:
        data = self._load()
        entry = {"at": time.time(), "author": self.user, "text": text}
        data["tickets"][key].setdefault("comments", []).append(entry)
        self._save(data)

    def comments(self, key: str) -> list[dict]:
        return list(self._load()["tickets"][key].get("comments", []))

    def has_ai_work(self, key: str) -> bool:
        return bool(self._load()["tickets"][key].get("ai_branch", False))

    def changes(self, key: str, since: float) -> list[dict]:
        raw = self._load()["tickets"][key]
        found = [{"kind": "comment", **c} for c in raw.get("comments", [])] + list(raw.get("events", []))
        return sorted((e for e in found if e["at"] > since), key=lambda e: e["at"])


TRACKERS = {"file": lambda cfg, user: FileTracker(cfg["path"], user)}


def make_tracker(cfg: dict, user: str = "") -> Tracker:
    return TRACKERS[cfg["kind"]](cfg, user)
