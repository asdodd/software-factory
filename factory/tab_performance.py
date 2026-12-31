"""The Performance page: charts how the factory has done over time."""

import csv
import datetime
import io
import time
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass, field
from html import escape
from statistics import median

from factory import kit_changes
from factory.board_tab import REPORTS, Source, Step, Tab, Task, choice
from factory.board_views import markdown
from factory.driver import is_draft
from factory.metrics import EXPECTED, OUTCOMES
from factory.store import read_events

DAYS, WEEKS = 14, 12


@dataclass(frozen=True)
class Merged:
    at: float
    started: float
    ready: float | None
    needed: int


@dataclass
class Period:
    name: str
    merged: list[Merged] = field(default_factory=list)
    needed: int = 0
    failed: int = 0

    @property
    def hours(self) -> float | None:
        return _middle([one.at - one.started for one in self.merged])


def _middle(seconds: list[float]) -> float | None:
    return median(seconds) / 3600 if seconds else None


def _needs_you(e: dict) -> bool:
    return e["kind"] == "flag" and e.get("topic") not in EXPECTED


def _failed(e: dict) -> bool:
    return e["kind"] == "wake" and not e["ok"]


def _merged(events: list[dict]) -> list[Merged]:
    """The merged tickets whose claim is in the events too."""
    found = []
    started: dict[str, float] = {}
    ready: dict[str, float] = {}
    needed: dict[str, int] = {}
    for e in events:
        key, kind = e["key"], e["kind"]
        if kind == "start":
            started[key] = e["at"]
            ready.pop(key, None)
            needed[key] = 0
        elif key not in started:
            continue
        elif kind == "flag" and e.get("topic") == "ready":
            ready.setdefault(key, e["at"])
        elif _needs_you(e):
            needed[key] += 1
        elif kind == "retire":
            begun = started.pop(key)
            if OUTCOMES.get(e["reason"]) == "merged":
                found.append(Merged(e["at"], begun, ready.get(key), needed[key]))
    return found


def _periods(events: list[dict], merged: list[Merged], today: datetime.date, by_week: bool) -> list[Period]:
    if by_week:
        monday = today - datetime.timedelta(days=today.weekday())
        starts = [monday - datetime.timedelta(weeks=n) for n in reversed(range(WEEKS))]
    else:
        starts = [today - datetime.timedelta(days=n) for n in reversed(range(DAYS))]
    found = {day: Period(f"{'Week of ' if by_week else ''}{day:%b} {day.day}") for day in starts}

    def at(when: float) -> Period | None:
        day = datetime.date.fromtimestamp(when)
        return found.get(day - datetime.timedelta(days=day.weekday()) if by_week else day)

    for one in merged:
        if period := at(one.at):
            period.merged.append(one)
    for e in events:
        if (_needs_you(e) or _failed(e)) and (period := at(e["at"])):
            period.needed += _needs_you(e)
            period.failed += _failed(e)
    return list(found.values())


def _time(hours: float | None) -> str:
    if hours is None:
        return "none"
    minutes = round(hours * 60)
    return f"{minutes} min" if minutes < 60 else f"{minutes // 60} h {minutes % 60} min"


def _count(value: float | None) -> str:
    return f"{value:.0f}" if value is not None else "none"


def _tile(name: str, value: str, before: str) -> str:
    return f"<li><p>{name}</p><b>{value}</b><p>{before} in the 7 days before</p></li>"


def _tiles(merged: list[Merged], now: float) -> str:
    week = 7 * 86400
    this = [one for one in merged if now - week < one.at <= now]
    last = [one for one in merged if now - 2 * week < one.at <= now - week]

    def alone(some: list[Merged]) -> str:
        return f"{sum(not one.needed for one in some)} of {len(some)}" if some else "none"

    def ready(some: list[Merged]) -> str:
        return _time(_middle([one.ready - one.started for one in some if one.ready is not None]))

    def waited(some: list[Merged]) -> str:
        return _time(_middle([one.at - one.ready for one in some if one.ready is not None]))

    shown: tuple[tuple[str, Callable[[list[Merged]], str]], ...] = (
        ("Tickets Merged", lambda some: str(len(some))),
        ("Claim to Ready for You", ready),
        ("Ready to Merged", waited),
        ("Merged Without a Question", alone),
    )
    return f'<ul class="tiles">{"".join(_tile(name, of(this), of(last)) for name, of in shown)}</ul>'


def _chart(
    title: str, periods: list[Period], value: Callable[[Period], float | None], said: Callable[[float | None], str]
) -> str:
    values = [value(period) for period in periods]
    top = max((one for one in values if one), default=0)
    highest = values.index(top) if top else -1
    columns = ""
    for n, (period, one) in enumerate(zip(periods, values, strict=True)):
        label = f"<b>{said(one)}</b>" if n == highest else ""
        height = 100 * (one or 0) / top if top else 0
        columns += f'<li><i style="height:{height:.1f}%">{label}</i><span>{period.name}: {said(one)}</span></li>'
    return (
        f'<figure><figcaption>{title}</figcaption><ol aria-hidden="true">{columns}</ol>'
        f'<p aria-hidden="true"><span>{periods[0].name}</span><span>{periods[-1].name}</span></p></figure>'
    )


HEADS = ("Tickets Merged", "Claim to Merged, Median", "Questions and Problems for You", "Failed Runs")


def _table(periods: list[Period]) -> str:
    rows = [(one.name, str(len(one.merged)), _time(one.hours), str(one.needed), str(one.failed)) for one in periods]
    text = io.StringIO()
    csv.writer(text).writerows([("Period", *HEADS), *rows])
    file = "data:text/csv;charset=utf-8," + urllib.parse.quote(text.getvalue())
    body = "".join(f"<tr>{''.join(f'<td>{escape(cell)}</td>' for cell in row)}</tr>" for row in reversed(rows))
    return (
        f"<details><summary>As a Table</summary><table><thead><tr><th>Period</th>"
        f"{''.join(f'<th>{head}</th>' for head in HEADS)}</tr></thead><tbody>{body}</tbody></table>"
        f'<a download="performance.csv" href="{file}">Download CSV</a></details>'
    )


def _section(name: str, periods: list[Period]) -> str:
    charts = (
        _chart(HEADS[0], periods, lambda one: len(one.merged), _count)
        + _chart(HEADS[1], periods, lambda one: one.hours, _time)
        + _chart(HEADS[2], periods, lambda one: one.needed, _count)
        + _chart(HEADS[3], periods, lambda one: one.failed, _count)
    )
    return f'<section data-by="{name}"><div class="charts">{charts}</div>{_table(periods)}</section>'


def _judged(one: kit_changes.Verdict, now: float) -> str:
    if not one.enough:
        return (
            f"Too few tickets to judge: {one.before.tickets} before and {one.after.tickets} after. "
            f"Each side needs {kit_changes.FEWEST}."
        )
    said = f"Better: {', '.join(one.better)}." if one.better else "Nothing got better."
    if not one.closed(now):
        ends = datetime.date.fromtimestamp(one.at + kit_changes.DAYS * 86400)
        return f"{said} Still counting until {ends:%b} {ends.day}."
    return said if one.better else f"{said} Recurring Tasks suggests to take it back."


def _change(one: kit_changes.Verdict, now: float) -> str:
    day = datetime.date.fromtimestamp(one.at)
    rows = "".join(
        f"<tr><td>{name}</td><td>{kit_changes.shown(was, name)}</td><td>{kit_changes.shown(after, name)}</td></tr>"
        for name, was, after in zip(kit_changes.MEASURES, one.before.values, one.after.values, strict=True)
    )
    table = (
        f"<table><thead><tr><th>Per Ticket</th><th>Before ({one.before.tickets})</th>"
        f"<th>After ({one.after.tickets})</th></tr></thead><tbody>{rows}</tbody></table>"
    )
    listed = "".join(markdown(change, "li", inline=True) for change in one.changes)
    return (
        f'<article data-row><p class="note">In use from {day:%b} {day.day}</p><ul>{listed}</ul>'
        f"<p><b>{_judged(one, now)}</b></p>{table if one.enough else ''}</article>"
    )


def _kit(source: Source, now: float) -> str:
    found = kit_changes.verdicts(source.state, now)
    if not found:
        return ""
    return (
        '<h3 class="when kit-head">Kit Changes</h3>'
        f'<p class="note">Tickets of the {kit_changes.DAYS} days before and after each change to a skill, AGENTS.md '
        "or the model list. Other changes in those days count too.</p>"
        f'<div class="kit">{"".join(_change(one, now) for one in found)}</div>'
    )


def view(source: Source, now: float) -> str:
    since = now - (WEEKS + 1) * 7 * 86400
    events = [e for e in read_events(source.state, since) if not is_draft(e["key"])]
    if not events:
        return "<p>Nothing has happened yet.</p>"
    merged, today = _merged(events), datetime.date.fromtimestamp(now)
    began = time.strftime("%B %d", time.localtime(events[0]["at"])).replace(" 0", " ")
    return (
        '<h3 class="when">The Last 7 Days</h3>'
        + _tiles(merged, now)
        + _section("day", _periods(events, merged, today, by_week=False))
        + _section("week", _periods(events, merged, today, by_week=True))
        + f'<p class="note">Counted from {began}. Times are medians, and include waiting for CI and for you.</p>'
        + _kit(source, now)
    )


TAB = Tab(
    group=REPORTS,
    place=30,
    name="performance",
    title="Performance",
    icon='<path d="M4 20V10M10 20V4M16 20v-8M22 20H2"/>',
    view=view,
    bar=choice(
        "Group",
        "E",
        '<option value="day">By Day</option><option value="week">By Week</option>',
        kind="field when",
    ),
    style="""
#performance h3 { margin: 0 0 8px; font-size: 14px; }
#performance:not([data-by=week]) section[data-by=week],
#performance[data-by=week] section[data-by=day] { display: none; }
#performance .tiles, #performance .charts { display: grid; gap: 12px; margin: 0 0 12px; padding: 0; list-style: none;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 230px), 1fr)); }
#performance .charts { grid-template-columns: repeat(auto-fit, minmax(min(100%, 500px), 1fr)); }
#performance .tiles li, #performance figure { margin: 0; padding: 12px 14px; background: var(--card);
  border: 1px solid var(--line); border-radius: 6px; }
#performance .tiles p { margin: 0; color: var(--dim); font-size: 13px; }
#performance .tiles b { display: block; margin: 2px 0; font-size: 26px; font-weight: 600; }
#performance figcaption { font-weight: 600; }
#performance ol { display: flex; height: 120px; margin: 26px 0 0; padding: 0; list-style: none;
  border-bottom: 1px solid var(--line); }
#performance ol li { position: relative; display: flex; flex: 1; align-items: flex-end; justify-content: center; }
#performance ol i { position: relative; width: calc(100% - 2px); max-width: 24px; background: var(--blue);
  border-radius: 4px 4px 0 0; font-style: normal; }
#performance ol li:hover i { opacity: .75; }
#performance ol b { position: absolute; bottom: 100%; left: 50%; translate: -50%; font-size: 13px;
  white-space: nowrap; }
#performance ol span { position: absolute; bottom: 100%; left: 50%; z-index: 1; translate: -50%; padding: 4px 8px;
  background: var(--bg); border: 1px solid var(--line); border-radius: 4px; font-size: 13px; white-space: nowrap;
  visibility: hidden; pointer-events: none; }
#performance ol li:hover span { visibility: visible; }
#performance ol li:nth-child(-n+3) :is(span, b) { left: 0; translate: none; }
#performance ol li:nth-last-child(-n+3) :is(span, b) { left: auto; right: 0; translate: none; }
#performance figure p { display: flex; justify-content: space-between; margin: 4px 0 0; color: var(--dim);
  font-size: 13px; }
#performance details { margin: 0 0 12px; overflow-x: auto; }
#performance td { font-variant-numeric: tabular-nums; }
#performance .note { color: var(--dim); font-size: 13px; }
:is(#performance) h3.kit-head { margin-top: 20px; }
.kit article { margin: 0 0 12px; padding: 10px 14px; background: var(--card); overflow-x: auto;
  border: 1px solid var(--line); border-radius: 6px; overflow-wrap: anywhere; }
.kit p { margin: 4px 0; }
.kit ul { margin: 4px 0; padding-left: 18px; }
""",
    script="""
{
  const page = document.querySelector("#performance"), group = page.querySelector("select");
  group.addEventListener("input", () => { page.dataset.by = group.value; });
}
""",
    keys={"performance": {"E": "Goes to Group"}},
    tour=(
        Step(
            "performance",
            "Performance",
            task=Task(
                "Group the numbers by week.",
                "#performance select",
                on="change",
            ),
        ),
    ),
    deeper=(
        Step(
            "performance",
            "The Numbers",
            "How many tickets finish and how long they take. Download CSV for your own charts.",
            at="#performance .tiles",
            task=Task(
                "Open the numbers as a table.",
                "#performance summary",
            ),
        ),
    ),
)
