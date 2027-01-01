"""The Rough Tickets page: lists tickets that went worse than usual. An agent looks into one when you ask it to."""

import json
import time
from html import escape
from statistics import median

from factory import investigate
from factory.board_tab import REPORTS, Rising, Source, Step, Tab, Things
from factory.board_views import link
from factory.looked import looked
from factory.names import names_of
from factory.trouble import DAYS, Course, recent, troubles

ASKED, SLOWER, FEWEST = 3, 3, 5


def _why(one: Course, usual: float | None, now: float) -> list[str]:
    said = [text for _, text in troubles(one, now).values()]
    if one.asked >= ASKED:
        said.append(f"It asked you {one.asked} times. The ticket may have said too little")
    if usual and one.ready and one.ready - one.began >= SLOWER * usual:
        times = (one.ready - one.began) / usual
        said.append(
            f"It took {round((one.ready - one.began) / 60)} min until it was ready, {times:.0f} times the usual"
        )
    return said


def _usual(courses: dict[str, Course]) -> float | None:
    times = [one.ready - one.began for one in courses.values() if one.ready]
    return median(times) if len(times) >= FEWEST else None


def things(source: Source, now: float) -> Things | None:
    """A trouble that happens again, or an agent's answer about a ticket, makes its row new."""
    courses = recent(source.state, now)
    usual, looks = _usual(courses), investigate.looks(source.state)
    found: Things = {}
    for key, one in courses.items():
        if not _why(one, usual, now):
            continue
        parts: dict[str, str | Rising] = {
            f"{key} {kind}": "" if kind == "repeated" else str(int(at)) for kind, (at, _) in troubles(one, now).items()
        }
        look = looks.get(key)
        if look and not investigate.waits(look):
            parts[f"{key} looked"] = json.dumps(look, sort_keys=True)
        found[key] = parts or {key: ""}
    return found


def view(source: Source, now: float) -> str:
    courses = recent(source.state, now)
    usual = _usual(courses)
    names = names_of(source.state)
    rows = ""
    for key, one in sorted(courses.items(), key=lambda pair: -pair[1].last):
        why = _why(one, usual, now)
        if not why:
            continue
        title, url = names.get(key, ("", ""))
        button = f'data-investigate="{escape(key)}"'
        reasons = "".join(f"<li>{escape(text)}</li>" for text in why)
        rows += (
            f'<section data-row data-thing="{escape(key)}"><h3>{link(key, url)}'
            f" {escape(title)}<span>{time.strftime('%b %d', time.localtime(one.last))}"
            f"</span></h3><ul>{reasons}</ul>"
            f"{looked(source.state, key, button, 'in the factory')}</section>"
        )
    seen = f"{len(courses)} tickets of the last {DAYS} days"
    note = f"From {seen}." + (f" The usual time from claim to ready is {round(usual / 60)} min." if usual else "")
    return f'<p class="note">{note}</p>' + (rows or "<p>None of them went badly.</p>")


TAB = Tab(
    group=REPORTS,
    place=40,
    name="trouble",
    title="Rough Tickets",
    icon='<circle cx="11" cy="11" r="6"/><path d="M16 16l5 5M11 8v3M11 14v0"/>',
    view=view,
    things=things,
    style="""
.tab#trouble section { margin: 0 0 10px; padding: 10px 14px; background: var(--card); border: 1px solid var(--line);
  border-left: 4px solid var(--needs); border-radius: 6px; overflow-wrap: anywhere; }
.tab#trouble h3 { display: flex; gap: 8px; margin: 0 0 4px; font-size: 14px; }
.tab#trouble h3 a { flex: none; white-space: nowrap; }
.tab#trouble h3 span { flex: none; margin-left: auto; color: var(--dim); font-weight: normal; }
.tab#trouble ul { margin: 0; padding-left: 18px; }
.tab#trouble section p { margin: 8px 0 0; color: var(--dim); font-size: 13px; }
.tab#trouble section button { margin: 8px 0 0; padding: 4px 12px; font-size: 13px; }
.tab#trouble .note { margin-bottom: 10px; color: var(--dim); font-size: 13px; }
""",
    script="""
{
  const page = document.querySelector("#trouble");
  page.addEventListener("click", (event) => {
    const key = event.target.dataset.investigate;
    if (key) once(page, async () => { if (await call(page, "", `investigate ${key}`)) await loadTables(); });
  });
}
""",
    tour=(
        Step(
            "trouble",
            "Rough Tickets",
        ),
    ),
    deeper=(
        Step(
            "trouble",
            "Learning From Rough Ones",
            "Investigate With an Agent finds why a ticket was hard, so that the next one is easier.",
            at="#trouble [data-investigate]",
        ),
    ),
)
