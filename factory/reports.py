"""Saves what the board shows above its columns: how the last pass went, the ready tickets and the models' limits."""

import subprocess

from factory import limits, line_up
from factory.claims import Claims
from factory.remote import NotFound
from factory.shared import Shared
from factory.store import (
    Health,
    LeftOut,
    Limits,
    Problem,
    UpNext,
    Waiting,
    read_health,
    read_limits,
    write_health,
    write_limits,
    write_up_next,
)
from factory.tracker import ServiceError

TEXT_CHARS = 20_000


class Reports:
    def __init__(self, shared: Shared, claims: Claims):
        self.shared = shared
        self.claims = claims
        self.asked = 0.0

    def save_health(self, now: float) -> None:
        """Keep this pass's problems, each with the time of the first pass in a row that had it."""
        before = {(p["key"], p["text"]): p["since"] for p in read_health(self.shared.state)["problems"]}
        write_health(
            self.shared.state,
            Health(
                at=now,
                problems=[
                    Problem(
                        key=p["key"],
                        text=p["text"],
                        service=p["service"],
                        since=before.get((p["key"], p["text"]), p["since"] or now),
                    )
                    for p in self.shared.problems
                ],
            ),
        )

    def save_up_next(self, now: float) -> None:
        if self.claims.up_next is not None:
            line_up.keep(self.shared.control, {t.key for t in self.claims.up_next})
            write_up_next(
                self.shared.state,
                UpNext(
                    at=now,
                    auto=self.claims.auto_claim,
                    tickets=[
                        Waiting(
                            key=t.key,
                            title=t.title,
                            priority=t.priority,
                            rank=t.rank,
                            status=t.status,
                            url=t.url,
                            repos=list(t.repos),
                            created=t.created,
                            waits_for=self.claims.held_back.get(t.key, []),
                            text=t.text[:TEXT_CHARS],
                        )
                        for t in self.claims.up_next
                    ],
                    left_out=[
                        LeftOut(key=t.key, title=t.title, url=t.url, why=why) for t, why in self.shared.tracker.left_out
                    ],
                ),
            )

    def save_limits(self, wanted: dict, now: float) -> None:
        """When an answer doesn't come, the last one stays, with its age."""
        last = max(self.asked, read_limits(self.shared.state)["at"])
        if limits.source(wanted) and now - last >= wanted.get("every_minutes", 0) * 60:
            self.asked = now
            try:
                write_limits(self.shared.state, Limits(at=now, models=limits.ask(wanted)))
            except (
                OSError,
                subprocess.SubprocessError,
                ValueError,
                TypeError,
                KeyError,
                AttributeError,
                ServiceError,
                NotFound,
            ) as e:
                self.shared.error("asking the provider for its limits", e)
