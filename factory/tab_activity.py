"""The Activity page: everything the factory did, newest first, in plain words."""

import json
import time
from collections.abc import Callable
from html import escape
from itertools import groupby
from pathlib import Path

from factory.board_tab import REPORTS, Source, Step, Tab, Task, choice
from factory.board_views import link
from factory.store import events_path, finished, read_up_next, read_watch, tracked

SHOWN = 400
TAIL_BYTES = 512 * 1024
GROUPS = ("Needs You", "Your Actions", "Agent Runs", "Finished", "Problems")


def _spent(seconds: float) -> str:
    minutes = round(seconds / 60)
    if minutes < 1:
        return "under a minute"
    return f"{minutes} min" if minutes < 60 else f"{minutes // 60} h {minutes % 60} min"


def _wake(e: dict) -> tuple[str, str]:
    who = "The reviewer" if e.get("role") == "review" else "The agent"
    spent = _spent(e.get("seconds") or 0)
    if e.get("ok"):
        return "Agent Runs", f"{who} worked for {spent}"
    why = f": {e['error']}" if e.get("error") else ""
    return "Problems", f"{who}'s run failed after {spent}{why}"


def _cleanup(e: dict) -> tuple[str, str]:
    kept = f", and kept {len(e['kept'])}" if e.get("kept") else ""
    return "Your Actions", f"Clean Up deleted {len(e.get('deleted', []))}{kept}"


def _planning(e: dict) -> tuple[str, str]:
    said = "An agent looked through the code for a plan"
    return ("Agent Runs", said) if e.get("ok") else ("Problems", f"{said}, and failed")


def _recurring(e: dict) -> tuple[str, str]:
    return ("Agent Runs", "A recurring task ran") if e.get("ok") else ("Problems", "A recurring task's run failed")


SAID: dict[str, Callable[[dict], tuple[str, str]]] = {
    "wake": _wake,
    "cleanup": _cleanup,
    "recurring": _recurring,
    "planning": _planning,
    "flag": lambda e: ("Needs You", e["reason"]),
    "prompt": lambda e: ("Your Actions", "You sent a message to its agent"),
    "cleaned": lambda e: ("Your Actions", "Marked as cleaned up"),
    "correction": lambda e: ("Your Actions", "A person commented on it"),
    "kit_change": lambda e: ("Finished", f"The factory now runs with: {'; '.join(e['changes'])}"),
    "wrap": lambda e: ("Finished", "Merged. Its agent looks back on the run"),
    "retire": lambda e: ("Finished", e["reason"].capitalize()),
    "restart": lambda e: ("Problems", f"The agent was restarted: {e['reason']}"),
    "interrupt": lambda e: ("Agent Runs", f"Its run was stopped: {e['reason']}"),
    "error": lambda e: ("Problems", e["reason"]),
    "start": lambda e: ("Your Actions" if "a person" in e["reason"] else "Agent Runs", f"Claimed: {e['reason']}"),
}
LEFT_OUT = {"clear", "ci"}


def _last(path: Path) -> list[dict]:
    """The newest events, reading only the end of a log that grows for as long as the factory runs."""
    try:
        with open(path, "rb") as f:
            size = f.seek(0, 2)
            f.seek(max(0, size - TAIL_BYTES))
            lines = f.read().splitlines()[1 if size > TAIL_BYTES else 0 :]
    except OSError:
        return []
    events = []
    for line in lines:
        try:
            events.append(json.loads(line))
        except ValueError:
            continue
    return [e for e in events if e.get("kind") not in LEFT_OUT][-SHOWN:]


def _tickets(state: Path) -> dict[str, tuple[str, str]]:
    """(title, link) of each ticket the factory still knows."""
    found = {t["key"]: (t["title"], t["url"]) for t in read_up_next(state)["tickets"]}
    for key in tracked(state):
        try:
            watch = read_watch(state, key)
        except (OSError, ValueError):
            continue
        found[key] = watch.get("title", ""), watch.get("url", "")
    return found | {t["key"]: (t["title"], t["url"]) for t in finished(state)}


def _said(e: dict) -> tuple[str, str]:
    return SAID.get(e["kind"], lambda e: ("Agent Runs", f"{e['kind']} {e.get('reason', '')}".strip()))(e)


def _rows(events: list[dict], tickets: dict[str, tuple[str, str]]) -> str:
    """Newest first. The same thing said again and again about a ticket is one row, with how often."""
    alike = [list(same) for _, same in groupby(events, key=lambda e: (e["key"], _said(e)))]
    return "".join(_row(same[0], len(same), tickets) for same in alike)


def _row(e: dict, times: int, tickets: dict[str, tuple[str, str]]) -> str:
    group, text = _said(e)
    if times > 1:
        text = f"{text} ({times} times)"
    title, url = tickets.get(e["key"], ("", ""))
    name = f"{link(e['key'], url)} <span>{escape(title)}</span>" if e["key"] != "-" else ""
    return (
        f'<li data-row data-kind="{group}"><time>{time.strftime("%H:%M", time.localtime(e["at"]))}</time>'
        f"<div><p>{escape(text[:1].upper() + text[1:])}</p>{f'<p class=about>{name}</p>' if name else ''}</div></li>"
    )


def view(source: Source, now: float) -> str:
    events, tickets = _last(events_path(source.state)), _tickets(source.state)
    days = groupby(reversed(events), key=lambda e: time.strftime("%A, %B %d", time.localtime(e["at"])))
    listed = "".join(f"<section><h3>{day}</h3><ul>{_rows(list(one), tickets)}</ul></section>" for day, one in days)
    return listed or "<p>Nothing has happened yet.</p>"


TAB = Tab(
    group=REPORTS,
    place=10,
    name="activity",
    title="Activity",
    icon='<path d="M3 12h4l3-8 4 16 3-8h4"/>',
    view=view,
    bar=choice(
        "Show",
        "E",
        '<option value="">Everything</option>' + "".join(f"<option>{name}</option>" for name in GROUPS),
        ' data-match="kind"',
        "field when",
    ),
    style="""
#activity h3 { margin: 18px 0 6px; font-size: 14px; }
#activity section:not(:has(li:not([hidden]))) { display: none; }
#activity ul { margin: 0; padding: 0; list-style: none; }
#activity li { display: flex; gap: 14px; padding: 8px 12px; border-left: 3px solid var(--dim); background: var(--card);
  border-bottom: 1px solid var(--line); overflow-wrap: anywhere; }
#activity li > div { min-width: 0; }
#activity p { margin: 0; }
#activity time { flex: none; font-variant-numeric: tabular-nums; }
#activity time, #activity .about { color: var(--dim); font-size: 13px; line-height: 21px; }
#activity [data-kind="Needs You"] { border-left-color: var(--needs); }
#activity [data-kind="Your Actions"] { border-left-color: var(--blue); }
#activity [data-kind="Finished"] { border-left-color: var(--green); }
#activity [data-kind="Problems"] { border-left-color: var(--failed); }
""",
    keys={"activity": {"E": "Goes to Show"}},
    tour=(
        Step(
            "activity",
            "Activity",
            task=Task(
                "Choose what to show.",
                "#activity select",
                on="change",
            ),
        ),
    ),
    deeper=(
        Step(
            "activity",
            "What Happened",
            "Every claim, agent run and merge, newest first.",
            at="#activity select",
            task=Task(
                "Show only what needs you.",
                "#activity select",
                on="change",
            ),
        ),
    ),
)
