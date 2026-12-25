"""The Rough Tickets page: tickets that went worse than usual, found in the event log without a model."""

import time
from dataclasses import dataclass, field
from html import escape
from statistics import median

from factory.board_tab import Source, Tab
from factory.board_views import link
from factory.driver import is_draft
from factory.metrics import EXPECTED
from factory.store import finished, read_events, read_watch, tracked

DAYS = 14
FAILED, ASKED, RUNS, SLOWER, FEWEST = 2, 3, 8, 3, 5


@dataclass
class Course:
    """How one claim of a ticket went."""

    began: float
    last: float
    runs: int = 0
    failed: int = 0
    restarts: int = 0
    asked: int = 0
    ready: float | None = None
    ended: bool = False
    errors: list[str] = field(default_factory=list)


def _courses(events: list[dict]) -> dict[str, Course]:
    """The last claim of each ticket."""
    found: dict[str, Course] = {}
    for e in events:
        key, kind = e["key"], e["kind"]
        if kind == "start":
            found[key] = Course(e["at"], e["at"])
        one = found.get(key)
        if one is None or one.ended:
            continue
        one.last = e["at"]
        if kind == "wake":
            one.runs += 1
            if not e["ok"]:
                one.failed += 1
                one.errors.append(str(e.get("error") or "no reason given"))
        elif kind == "restart":
            one.restarts += 1
        elif kind == "flag" and e.get("topic") == "ready":
            one.ready = one.ready or e["at"]
        elif kind == "flag" and e.get("topic") not in EXPECTED:
            one.asked += 1
        elif kind == "retire":
            one.ended = True
    return found


def _why(one: Course, usual: float | None) -> list[str]:
    said = []
    if one.failed >= FAILED:
        said.append(f"{one.failed} runs failed, the last with: {one.errors[-1]}")
    if one.restarts:
        said.append(f"Its agent went silent and was restarted {one.restarts} time{'s' if one.restarts > 1 else ''}")
    if one.asked >= ASKED:
        said.append(f"It asked you {one.asked} times, so the ticket may have said too little")
    if one.runs >= RUNS:
        said.append(f"It took {one.runs} runs")
    if usual and one.ready and one.ready - one.began >= SLOWER * usual:
        times = (one.ready - one.began) / usual
        said.append(
            f"It took {round((one.ready - one.began) / 60)} min until it was ready, {times:.0f} times the usual"
        )
    return said


def _names(source: Source) -> dict[str, tuple[str, str]]:
    found = {}
    for key in tracked(source.state):
        try:
            watch = read_watch(source.state, key)
        except (OSError, ValueError):
            continue
        found[key] = watch.get("title", ""), watch.get("url", "")
    return found | {t["key"]: (t["title"], t["url"]) for t in finished(source.state)}


def view(source: Source, now: float) -> str:
    courses = _courses([e for e in read_events(source.state, now - DAYS * 86400) if not is_draft(e["key"])])
    times = [one.ready - one.began for one in courses.values() if one.ready]
    usual = median(times) if len(times) >= FEWEST else None
    names = _names(source)
    rows = ""
    for key, one in sorted(courses.items(), key=lambda pair: -pair[1].last):
        why = _why(one, usual)
        if not why:
            continue
        title, url = names.get(key, ("", ""))
        reasons = "".join(f"<li>{escape(text)}</li>" for text in why)
        rows += (
            f"<section data-row><h3>{link(key, url)}"
            f" {escape(title)}<span>{time.strftime('%b %d', time.localtime(one.last))}"
            f"</span></h3><ul>{reasons}</ul></section>"
        )
    seen = f"{len(courses)} tickets of the last {DAYS} days"
    note = f"From {seen}." + (f" The usual time from claim to ready is {round(usual / 60)} min." if usual else "")
    return f'<p class="note">{note}</p>' + (rows or "<p>None of them went badly.</p>")


TAB = Tab(
    place=40,
    name="trouble",
    title="Rough Tickets",
    icon='<circle cx="11" cy="11" r="6"/><path d="M16 16l5 5M11 8v3M11 14v0"/>',
    view=view,
    style="""
.tab#trouble section { margin: 0 0 10px; padding: 10px 14px; background: var(--card); border: 1px solid var(--line);
  border-left: 4px solid var(--needs); border-radius: 6px; overflow-wrap: anywhere; }
.tab#trouble h3 { display: flex; gap: 8px; margin: 0 0 4px; font-size: 14px; }
.tab#trouble h3 span { flex: none; margin-left: auto; color: var(--dim); font-weight: normal; }
.tab#trouble ul { margin: 0; padding-left: 18px; }
.tab#trouble .note { margin-bottom: 10px; color: var(--dim); font-size: 13px; }
""",
)
