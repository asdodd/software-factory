"""The Rough Tickets page: lists tickets that went worse than usual. An agent looks into one when you ask it to."""

import time
from html import escape
from statistics import median

from factory import investigate, recurring
from factory.board_tab import REPORTS, Source, Tab
from factory.board_views import link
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


def _look(key: str, look: investigate.Look | None, going: bool, error: str) -> str:
    button = f'<button type="button" data-investigate="{escape(key)}">{{}}</button>'
    if look is None:
        return button.format("Investigate With an Agent")
    if investigate.waits(look):
        if going:
            return "<p>An agent is looking into it.</p>"
        failed = f'<p class="problem">The last try failed, so it tries again: {escape(error)}</p>' if error else ""
        return failed or "<p>An agent will look into it as soon as one is free.</p>"
    count = look.get("found", 0)
    said = (
        f'An agent looked into it and suggested {count} change{"s" if count > 1 else ""} on <a href="#recurring">'
        "Recurring Tasks</a>."
        if count
        else "An agent looked into it and found nothing to change in the factory."
    )
    return f"<p>{said}</p>{button.format('Investigate Again')}"


def view(source: Source, now: float) -> str:
    courses = recent(source.state, now)
    times = [one.ready - one.began for one in courses.values() if one.ready]
    usual = median(times) if len(times) >= FEWEST else None
    names, looks = names_of(source.state), investigate.looks(source.state)
    up, going = investigate.next_up(source.state), recurring.running(source.state, investigate.TASK)
    error = recurring.read_run(source.state, investigate.TASK).get("error", "")
    rows = ""
    for key, one in sorted(courses.items(), key=lambda pair: -pair[1].last):
        why = _why(one, usual, now)
        if not why:
            continue
        title, url = names.get(key, ("", ""))
        reasons = "".join(f"<li>{escape(text)}</li>" for text in why)
        rows += (
            f"<section data-row><h3>{link(key, url)}"
            f" {escape(title)}<span>{time.strftime('%b %d', time.localtime(one.last))}"
            f"</span></h3><ul>{reasons}</ul>"
            f"{_look(key, looks.get(key), going and key == up, error if key == up else '')}</section>"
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
    style="""
.tab#trouble section { margin: 0 0 10px; padding: 10px 14px; background: var(--card); border: 1px solid var(--line);
  border-left: 4px solid var(--needs); border-radius: 6px; overflow-wrap: anywhere; }
.tab#trouble h3 { display: flex; gap: 8px; margin: 0 0 4px; font-size: 14px; }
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
)
