"""Saves what the board shows above its columns: how the last pass went, the ready tickets and the models' limits."""

import subprocess

from factory import limits
from factory.claims import Claims
from factory.shared import Shared
from factory.store import (
    Health,
    Limits,
    Problem,
    UpNext,
    Waiting,
    read_health,
    write_health,
    write_limits,
    write_up_next,
)


class Reports:
    def __init__(self, shared: Shared, claims: Claims):
        self.shared = shared
        self.claims = claims

    def save_health(self, now: float) -> None:
        """Keep this pass's problems, each with the time of the first pass in a row that had it."""
        before = {(p["key"], p["text"]): p["since"] for p in read_health(self.shared.state)["problems"]}
        write_health(self.shared.state, Health(at=now, problems=[
            Problem(key=p["key"], text=p["text"], service=p["service"],
                    since=before.get((p["key"], p["text"]), now)) for p in self.shared.problems]))

    def save_up_next(self, now: float) -> None:
        if self.claims.up_next is not None:
            write_up_next(self.shared.state, UpNext(at=now, auto=self.claims.auto_claim, tickets=[
                Waiting(key=t.key, title=t.title, priority=t.priority, rank=t.rank, status=t.status, url=t.url,
                        repos=list(t.repos), created=t.created) for t in self.claims.up_next]))

    def save_limits(self, wanted: dict, now: float) -> None:
        """When an answer doesn't come, the last one stays, with its age."""
        if wanted.get("command"):
            try:
                found = limits.ask(wanted["command"], wanted.get("models", {}))
                write_limits(self.shared.state, Limits(at=now, models=found))
            except (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError, AttributeError) as e:
                self.shared.error("asking the provider for its limits", e)
