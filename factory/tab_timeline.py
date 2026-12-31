"""The Timeline page: when each ticket's agent worked and when it waited."""

import time
from dataclasses import dataclass, field
from html import escape

from factory.board_tab import REPORTS, Source, Step, Tab, Task, choice
from factory.board_views import link
from factory.driver import is_draft
from factory.metrics import EXPECTED
from factory.names import names_of
from factory.store import read_events

RANGES = ((12, "Last 12 Hours"), (24, "Last 24 Hours"), (72, "Last 3 Days"), (168, "Last 7 Days"))
FIRST = 24
KEPT_DAYS = 30
TICKS = 6
CI, IDLE, OTHER, YOU, READY, WORK, FAILED = "ci", "idle", "other", "you", "ready", "work", "failed"
Span = tuple[str, float, float]
NAMES = {
    WORK: "Agent at Work",
    YOU: "Waiting for Your Answer",
    READY: "Ready for Your Review",
    CI: "Waiting on CI",
    IDLE: "Not Running",
    OTHER: "Waiting, Before CI Was Recorded",
    FAILED: "Failed Run",
}
ANSWERED = ("clear", "prompt", "wrap", "retire")


@dataclass
class Claim:
    key: str
    start: float
    end: float
    waits: list[Span] = field(default_factory=list)
    runs: list[Span] = field(default_factory=list)
    ci: list[Span] = field(default_factory=list)
    known: float | None = None
    """Since when the log says whether its CI ran. Older logs don't."""

    def spans(self) -> list[Span]:
        """All of its time, each moment once. What a person or the agent did counts before CI."""
        busy = [*self.waits, *self.runs]
        busy += _without(self.ci, busy)
        known = self.end if self.known is None else self.known
        return _without([(OTHER, self.start, known), (IDLE, known, self.end)], busy) + busy


def _without(spans: list[Span], taken: list[Span]) -> list[Span]:
    """What is left of the spans outside those that are taken."""
    left = []
    for kind, at, end in spans:
        for _, a, b in sorted(taken, key=lambda one: one[1]):
            if at < a < end:
                left.append((kind, at, a))
            if a < end:
                at = max(at, b)
        if at < end:
            left.append((kind, at, end))
    return left


def _claims(events: list[dict], now: float) -> list[Claim]:
    found: list[Claim] = []
    current: dict[str, Claim] = {}
    asks: dict[str, tuple[str, float]] = {}
    checks: dict[str, float] = {}

    def answered(one: Claim, at: float) -> None:
        if one.key in asks:
            kind, since = asks.pop(one.key)
            one.waits.append((kind, since, max(since, at)))

    def checked(one: Claim, at: float) -> None:
        if one.key in checks:
            one.ci.append((CI, checks.pop(one.key), at))

    for e in events:
        key, kind, at = e["key"], e["kind"], e["at"]
        if kind == "start":
            asks.pop(key, None)
            checks.pop(key, None)
            current[key] = Claim(key, at, now)
            found.append(current[key])
        one = current.get(key)
        if one is None:
            continue
        if kind == "wake":
            begun = max(one.start, at - float(e.get("seconds") or 0))
            answered(one, begun)
            one.runs.append((WORK if e["ok"] else FAILED, begun, at))
        elif kind == "flag":
            answered(one, at)
            asks[key] = READY if e.get("topic") in EXPECTED else YOU, at
        elif kind in ANSWERED:
            answered(one, at)
        elif kind == "ci":
            if one.known is None:
                one.known = one.start if e["whole"] else at
            checked(one, at)
            if e["running"]:
                checks[key] = at
        if kind == "retire":
            checked(one, at)
            one.end = at
            del current[key]
    for one in current.values():
        answered(one, now)
        checked(one, now)
    return found


def _spent(seconds: float) -> str:
    minutes = round(seconds / 60)
    return f"{minutes} min" if minutes < 60 else f"{minutes // 60} h {minutes % 60} min"


def _clock(at: float, days: bool) -> str:
    return time.strftime("%b %d %H:%M" if days else "%H:%M", time.localtime(at))


def _inside(parts: list[Span], start: float, end: float) -> list[Span]:
    return [(kind, max(a, start), min(b, end)) for kind, a, b in parts if b > start and a < end]


def _row(one: Claim, start: float, end: float, name: tuple[str, str], totals: dict[str, float]) -> str:
    parts = _inside(one.spans(), start, end)
    spent = {kind: sum(b - a for which, a, b in parts if which == kind) for kind in NAMES}
    for kind, seconds in spent.items():
        totals[kind] += seconds
    days = end - start > 86400
    scale = 100 / (end - start)
    bars = "".join(
        f'<i class="{kind}" style="left:{(a - start) * scale:.2f}%;width:{(b - a) * scale:.2f}%">'
        f"<span>{NAMES[kind]}: {_clock(a, days)} to {_clock(b, days)}, {_spent(b - a)}</span></i>"
        for kind, a, b in parts
    )
    told = ", ".join(
        f"{said} {_spent(spent[kind])}"
        for kind, said in (
            (WORK, "worked"),
            (YOU, "waited for you"),
            (READY, "ready for you"),
            (CI, "waited on CI"),
            (IDLE, "not running"),
            (FAILED, "failed"),
        )
        if spent[kind] >= 60
    )
    title, url = name
    return (
        f'<li><p>{link(one.key, url)} {escape(title)} <span class="told">{told}</span></p>'
        f'<div class="track">{bars}</div></li>'
    )


def _range(hours: int, claims: list[Claim], names: dict[str, tuple[str, str]], now: float) -> str:
    start = now - hours * 3600
    shown = [one for one in reversed(claims) if one.end > start]
    if not shown:
        return f'<section data-hours="{hours}"><p>No ticket was claimed then.</p></section>'
    totals = dict.fromkeys(NAMES, 0.0)
    rows = "".join(_row(one, start, now, names.get(one.key, ("", "")), totals) for one in shown)
    ticks = "".join(f"<span>{_clock(start + n * (now - start) / TICKS, hours > 24)}</span>" for n in range(TICKS))
    every = sum(totals.values()) or 1
    key = "".join(
        f'<li><i class="{kind}"></i>{said} <b>{100 * totals[kind] / every:.0f}%</b></li>'
        for kind, said in NAMES.items()
        if totals[kind]
    )
    return (
        f'<section data-hours="{hours}"><ul class="key">{key}</ul><div class="ticks" aria-hidden="true">{ticks}</div>'
        f'<ol>{rows}</ol><p class="note">The shares are of the time that tickets were claimed.</p></section>'
    )


def view(source: Source, now: float) -> str:
    events = [e for e in read_events(source.state, now - KEPT_DAYS * 86400) if not is_draft(e["key"])]
    claims, names = _claims(events, now), names_of(source.state)
    return "".join(_range(hours, claims, names, now) for hours, _ in RANGES)


TAB = Tab(
    group=REPORTS,
    place=15,
    name="timeline",
    title="Timeline",
    icon='<path d="M3 6h9M8 12h10M5 18h7"/>',
    view=view,
    bar=choice(
        "Time",
        "E",
        "".join(
            f'<option value="{hours}"{" selected" if hours == FIRST else ""}>{name}</option>' for hours, name in RANGES
        ),
        kind="field when",
    ),
    style="""
#timeline section { display: none; }
"""
    + "".join(
        f"#timeline[data-hours='{hours}'] section[data-hours='{hours}']{{display:block}}\n" for hours, _ in RANGES
    )
    + """
#timeline ol, #timeline .key { margin: 0; padding: 0; list-style: none; }
#timeline .key { display: flex; flex-wrap: wrap; gap: 6px 18px; margin-bottom: 14px; font-size: 13px; }
#timeline .key i { display: inline-block; width: 12px; height: 12px; margin-right: 6px; border-radius: 3px;
  vertical-align: -1px; }
#timeline .ticks { display: flex; color: var(--dim); font-size: 12px; }
#timeline .ticks span { flex: 1; padding-left: 4px; border-left: 1px solid var(--line); white-space: nowrap; }
#timeline ol li { padding: 8px 0; border-top: 1px solid var(--line); }
#timeline ol p { margin: 0 0 4px; font-size: 13px; overflow-wrap: anywhere; }
#timeline .told { color: var(--dim); }
#timeline .track { position: relative; height: 14px; }
#timeline .track i { position: absolute; top: 0; height: 100%; min-width: 2px; border-radius: 3px; }
#timeline .track :is(.ci, .idle, .other) { top: 5px; height: 4px; }
.tab#timeline i.ci { background: var(--teal); }
.tab#timeline i.idle { background: var(--line); }
.tab#timeline i.other { background: repeating-linear-gradient(90deg, var(--line) 0 4px, transparent 4px 7px); }
#timeline i.you { background: var(--needs); }
#timeline i.ready { background: var(--green); }
#timeline i.work { background: var(--blue); }
#timeline i.failed { background: var(--failed); }
#timeline .track span { position: absolute; bottom: 100%; left: 0; z-index: 1; padding: 4px 8px; background: var(--bg);
  color: var(--ink); border: 1px solid var(--line); border-radius: 4px; font-size: 13px; font-style: normal;
  white-space: nowrap; visibility: hidden; pointer-events: none; }
#timeline .track i.late span { left: auto; right: 0; }
#timeline .track i:hover span { visibility: visible; }
#timeline .note { color: var(--dim); font-size: 13px; }
""",
    script="""
const page = document.querySelector("#timeline"), range = page.querySelector("select");
function pick() {
  page.dataset.hours = range.value;
  for (const row of page.querySelectorAll("ol li")) {
    row.toggleAttribute("data-row", row.closest("section").dataset.hours === range.value);
  }
  applyFilter();
}
new MutationObserver(pick).observe(page.querySelector(".found"), {childList: true});
range.addEventListener("input", pick);
page.addEventListener("pointerover", ({target}) => {
  if (target.matches(".track i")) target.classList.toggle("late", target.offsetLeft > page.clientWidth / 2);
});
pick();
""",
    keys={"timeline": {"E": "Goes to Time"}},
    tour=(
        Step(
            "timeline",
            "Timeline",
            task=Task(
                "Choose how far back to look.",
                "#timeline select",
                on="change",
            ),
        ),
    ),
    deeper=(
        Step(
            "timeline",
            "Over Time",
            "Each ticket is a line: when an agent worked, and when it waited for you.",
            at="#timeline .key, #timeline section",
        ),
    ),
)
