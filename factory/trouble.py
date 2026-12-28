"""The factory's own trouble, found in the event log without a model.

The Rough Tickets page shows it ticket by ticket. The supervisor turns it into suggestions on the Recurring
page, one for each kind of trouble. A dismissed one, or one with a ticket, comes back only for what happened
after what it listed.
"""

import secrets
import time
from dataclasses import dataclass, field
from pathlib import Path

from factory import recurring
from factory.driver import is_draft
from factory.metrics import EXPECTED
from factory.store import read_events
from factory.version import KIT, hosted_at

TASK = "trouble"
DAYS = 14
FAILED, RUNS, AGAIN, STILL_DAYS = 2, 8, 2, 2
GOING = ("start", "wake", "restart")
KINDS = {
    "still": ("Stop tickets from sitting still", "These were left part way, with nothing said to you."),
    "failed": ("Stop agent runs from failing", "Runs of these failed or went silent."),
    "repeated": ("Cut down the runs a ticket takes", "These took many runs."),
    "review": ("Get review fixes right the first time", "A review of these asked for changes again."),
}


@dataclass
class Course:
    """How one claim of a ticket went."""

    began: float
    last: float
    last_kind: str = "start"
    runs: int = 0
    repeated_at: float = 0
    failed: int = 0
    failed_at: float = 0
    restarts: int = 0
    restarted_at: float = 0
    reviews: int = 0
    corrections: int = 0
    majors: int = 0
    major_at: float = 0
    asked: int = 0
    ready: float | None = None
    ended: bool = False
    errors: list[str] = field(default_factory=list)


def courses(events: list[dict]) -> dict[str, Course]:
    """The last claim of each ticket."""
    found: dict[str, Course] = {}
    for e in events:
        key, kind, at = e["key"], e["kind"], e["at"]
        if kind == "start":
            found[key] = Course(at, at)
        one = found.get(key)
        if one is None or one.ended or kind == "ci":
            continue
        if kind in ("prompt", "correction"):
            one.corrections += 1
            if kind == "correction":
                continue
        one.last, one.last_kind = at, kind
        if kind == "wake":
            one.runs += 1
            if one.runs >= RUNS:
                one.repeated_at = at
            one.reviews += e["ok"] and e.get("role") == "review"
            if not e["ok"]:
                one.failed += 1
                one.failed_at = at
                one.errors.append(str(e.get("error") or "no reason given"))
            if e.get("major"):
                one.majors += 1
                one.major_at = at
        elif kind == "restart":
            one.restarts += 1
            one.restarted_at = at
        elif kind == "flag" and e.get("topic") == "ready":
            one.ready = one.ready or at
        elif kind == "flag" and e.get("topic") not in EXPECTED:
            one.asked += 1
        elif kind == "retire":
            one.ended = True
    return found


def recent(state: str | Path, now: float) -> dict[str, Course]:
    return courses([e for e in read_events(state, now - DAYS * 86400) if not is_draft(e["key"])])


def troubles(one: Course, now: float) -> dict[str, tuple[float, str]]:
    """{kind: (when it last happened, what to say of the ticket)}"""
    found = {}
    if not one.ended and not one.ready and one.last_kind in GOING and now - one.last >= STILL_DAYS * 86400:
        found["still"] = one.last, f"Nothing has happened for {int((now - one.last) // 86400)} days"
    said = []
    if one.failed >= FAILED:
        said.append(f"{one.failed} runs failed, the last with: {one.errors[-1]}")
    if one.restarts:
        said.append(f"Its agent went silent and was restarted {one.restarts} time{'s' if one.restarts > 1 else ''}")
    if said:
        at = max(one.failed_at if one.failed >= FAILED else 0, one.restarted_at)
        found["failed"] = at, ". ".join(said)
    if one.runs >= RUNS:
        found["repeated"] = one.repeated_at, f"It took {one.runs} runs"
    if one.majors >= AGAIN:
        found["review"] = one.major_at, f"A review asked for changes {one.majors} times"
    return found


def _plan(kind: str, tickets: dict[str, list]) -> str:
    listed = "\n".join(f"- {key}: {why}" for key, (_, why) in sorted(tickets.items()))
    return (f"{KINDS[kind][1]} Find the cause in the factory and fix it.\n\n{listed}"[: recurring.PLAN_CHARS]).rstrip()


def _kit_name() -> str:
    home = hosted_at()
    return home[1].rsplit("/", 1)[-1] if home else KIT.name


def notice(state: str | Path, now: float | None = None) -> None:
    """Add to the suggestions what has happened since they were last written."""
    now = time.time() if now is None else now
    hits: dict[str, dict[str, list]] = {}
    for key, course in recent(state, now).items():
        for kind, (at, why) in troubles(course, now).items():
            hits.setdefault(kind, {})[key] = [at, why]
    if not hits:
        return
    with recurring.lock(state):
        known = [one for one in recurring.items(state) if one["task"] == TASK]
        for kind, found in hits.items():
            mine = [one for one in known if one.get("trouble") == kind]
            dealt: dict[str, float] = {}
            for one in mine:
                if one["state"] != "new":
                    for key, (at, _) in one.get("tickets", {}).items():
                        dealt[key] = max(at, dealt.get(key, 0))
            fresh = {key: hit for key, hit in found.items() if hit[0] > dealt.get(key, 0)}
            waiting = next((one for one in mine if one["state"] == "new"), None)
            if not fresh or (waiting and (waiting.get("ticket") or waiting.get("branch"))):
                continue
            before = waiting.get("tickets", {}) if waiting else {}
            tickets = {**before, **fresh}
            if tickets == before:
                continue
            plan = _plan(kind, tickets)
            item = waiting or recurring.Item(
                id=secrets.token_hex(4),
                task=TASK,
                repo=_kit_name(),
                title=KINDS[kind][0],
                plan=plan,
                state="new",
                at=now,
                trouble=kind,
                made=plan,
            )
            if item["plan"] == item.get("made"):
                item["plan"] = plan
            item.update({"made": plan, "tickets": tickets})
            recurring.write_item(state, item)
