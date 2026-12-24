"""What the served page shows besides the cards: a ticket's context, the ready and completed tickets, and the models.

Each is a piece of HTML with everything from outside escaped. A context holds
the whole conversation, which no check has read: show it to a person only.
"""

import json
import re
import time
from datetime import datetime
from html import escape
from itertools import chain
from typing import NamedTuple

from factory.latest import Message
from factory.recurring import OUTPUTS, Item, Run, Task
from factory.store import Finished, Model, ModelLimit, Waiting

DOCUMENTS = {"SPEC.md": "Plan", "DESIGN.md": "Design", "STATE.md": "Where the work stands"}
MERGED = "merged and closed"
UNKNOWN = "somebody"
SAME_TURN_SECONDS = 300
COMMENTS = ("comment", "mr_comment")
PROMPTS = {
    "Factory review for ": "Asked the review agent to check the MR.",
    "Factory stop for ": "Asked the agent to save its work and stop.",
}
NOTES = {
    "start": "Started the agent on this ticket.",
    "review": "Asked for a review of the MR.",
    "findings": "Passed on the review's findings.",
}
FENCED = re.compile(r"^```[^\n]*\n(.*?)^```[^\n]*$", re.M | re.S)


class Context(NamedTuple):
    heading: str
    note: str
    url: str
    mrs: list[tuple[str, str]]
    documents: dict[str, str]
    talk: list[tuple[str, Message]]
    approve: bool
    closed_to: str
    kind: str
    label: str


def age(seconds: float) -> str:
    for size, unit in ((86400, "d"), (3600, "h"), (60, "m")):
        if seconds >= size:
            return f"{int(seconds // size)}{unit}"
    return "now"


def link(text: str, url: str) -> str:
    if not url.startswith(("http://", "https://")):
        return escape(text)
    return f'<a href="{escape(url)}" target="_blank" rel="noopener noreferrer">{escape(text)}</a>'


def _when(at: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(at))


def _line(text: str) -> str:
    mark, _, rest = text.partition(" ")
    if rest and mark in ("#", "##", "###", "####"):
        return f"<h4>{escape(rest)}</h4>"
    if rest and mark in ("-", "*"):
        return f'<p class="item">{escape(rest)}</p>'
    return f"<p>{escape(text)}</p>" if text.strip() else ""


def _prose(text: str) -> str:
    """A Markdown document with its headings, lists and code set apart, and the rest as written."""
    return "".join(
        f"<pre>{escape(part)}</pre>" if i % 2 else "".join(map(_line, part.splitlines()))
        for i, part in enumerate(FENCED.split(text))
    )


def _sent(event: dict, prompt: Message) -> float:
    """When a message was sent. Prompts from before they said so have only their own time."""
    try:
        return datetime.fromisoformat(event["sent"]).timestamp()
    except (KeyError, TypeError, ValueError):
        return prompt.at


def _told(prompt: Message) -> list[tuple[str, Message]]:
    """What the factory passed on to an agent, each part under who said it. A prompt it can't read stays whole."""
    for start, note in PROMPTS.items():
        if start in prompt.text:
            return [("Factory", Message(prompt.at, note))]
    try:
        events = [json.loads(line) for line in prompt.text.splitlines() if line.startswith("{")]
    except ValueError:
        events = []
    found = []
    for event in events:
        kind, text, where = event.get("kind"), str(event.get("text", "")), event.get("mr")
        who = "Factory"
        if event.get("from_person") is True:
            who = "You"
        elif kind in COMMENTS:
            who = f"Comment by {event.get('author', UNKNOWN)}"
        if where and who != "Factory":
            who += f", on {where}"
        if who == "Factory":
            found.append((who, Message(prompt.at, NOTES.get(kind, text))))
        else:
            found.append((who, Message(_sent(event, prompt), text)))
    return found or [("Factory", prompt)]


def _talk(turns: list[tuple[str, Message]]) -> str:
    """The conversation by day. Messages soon after another by the same speaker share its heading."""
    parts, day, last, at = [], "", "", 0.0
    told = [_told(message) if who == "Factory" else [(who, message)] for who, message in turns]
    for who, message in sorted(chain.from_iterable(told), key=lambda turn: turn[1].at):
        moment = time.localtime(message.at)
        today = f"{time.strftime('%A, %B', moment)} {moment.tm_mday}, {moment.tm_year}"
        if today != day:
            parts.append(f'<p class="day">{today}</p>')
        head = f"<p><b>{escape(who)}</b><span>{time.strftime('%H:%M', moment)}</span></p>"
        if who == last != "Factory" and today == day and message.at - at < SAME_TURN_SECONDS:
            head = ""
        parts.append(f'<div class="turn" data-who="{escape(who)}">{head}<pre>{escape(message.text)}</pre></div>')
        day, last, at = today, who, message.at
    return "".join(parts)


def context_html(c: Context) -> str:
    links = [link("Open the Ticket", c.url)] if c.url else []
    links += [link(name, url) for name, url in c.mrs]
    documents = "".join(
        f'<details{"" if name == "STATE.md" else " open"}><summary>{DOCUMENTS[name]}</summary>'
        f"<div>{_prose(text)}</div></details>"
        for name, text in c.documents.items()
    )
    label = f'<p class="tag">{escape(c.label)}</p>' if c.label else ""
    return (
        f'<div class="context" data-approve="{"yes" if c.approve else ""}" '
        f'data-closed="{escape(c.closed_to)}" data-kind="{c.kind}" data-heading="{escape(c.heading)}">'
        f"{label}<p>{escape(c.note)}</p><p class=\"links\">{''.join(links)}</p>{documents}"
        f"<h3>Conversation</h3>{_talk(c.talk) or '<p>This machine has no log of its conversation.</p>'}</div>"
    )


def _row(cells: tuple[str, ...], at: float, rank: int, repos: list[str], result: str = "") -> str:
    data = f'data-at="{at}" data-rank="{rank}" data-repo="{escape("|".join(repos))}" data-result="{result}"'
    return f"<tr {data}>" + "".join(f"<td>{cell}</td>" for cell in cells) + "</tr>"


def ready_html(tickets: list[Waiting], at: float, problems: dict[str, str]) -> str:
    rows = []
    for t in tickets:
        key, created, repos = t["key"], t["created"], t["repos"]
        names = escape(", ".join(t["waits_for"]))
        held = f' data-waits="{names}" title="Waits for {names}" disabled' if names else ""
        claim = f'<button type="button" data-claim="{escape(key)}"{held}>Claim</button>'
        waits = f'<p class="waits">Waits for {names}</p>' if names else ""
        problem = f'<p class="problem">{escape(problems[key])}</p>' if key in problems else ""
        rows.append(
            _row(
                (
                    _when(created) if created else "",
                    link(key, t["url"]),
                    escape(t["title"]) + waits + problem,
                    escape(t["priority"]),
                    escape(", ".join(repos)),
                    escape(t["status"]),
                    claim,
                ),
                created,
                t["rank"],
                repos,
            )
        )
    return f"<table data-at=\"{at}\"><tbody>{''.join(rows)}</tbody></table>"


def _button(label: str, do: str, hot: str = "", sure: str = "", **given: str) -> str:
    request = escape(json.dumps({"do": do, **given}))
    ask = f' data-sure="{escape(sure)}"' if sure else ""
    return f'<button type="button" data-recur="{request}"{ask}>{escape(label)}</button>{hot}'


def _item(one: Item, task: Task | None) -> str:
    built = one.get("branch", "")
    where = link("Compare With the Default Branch", one.get("compare", ""))
    state = f'<p class="links">{where} <span>{escape(built)}</span></p>' if built else ""
    if not built and task and task["output"] != "suggest" and not one.get("ticket"):
        state = (
            '<p class="problem">Its branch could not be built: ' + escape(one.get("error", "")) + "</p>"
            if one.get("error")
            else "<p>Its branch is waiting to be built.</p>"
        )
    name = one["id"]
    buttons = [
        _button("Make MR" if built else "Make Ticket + MR", "ticket", item=name, **{"as": "mr"}),
        "" if built else _button("Make Ticket + Branch", "ticket", item=name, **{"as": "branch"}),
        (
            _button("Delete Branch", "dismiss", sure="Delete Branch", item=name)
            if built
            else _button("Dismiss", "dismiss", item=name)
        ),
    ]
    if one.get("ticket"):
        state = f"<p>Ticket {escape(one['ticket'])} is being made.</p>"
        buttons = [_button("Try Again", "ticket", item=name, **{"as": "mr"})]
    return (
        f'<li data-item="{escape(name)}"><h3>{escape(one["title"])}<span>{escape(one["repo"])}</span></h3>'
        f"<p>{escape(one['plan'])}</p>{state}<p class=\"calls\">{''.join(buttons)}</p></li>"
    )


def _task(one: Task, run: Run, waiting: int, alive: bool) -> str:
    days = f"{one['every_days']} day{'s' if one['every_days'] != 1 else ''}"
    when = (
        "Running now"
        if alive
        else (
            "Paused"
            if not one["on"]
            else (
                "Waiting for a free agent"
                if run.get("now")
                else f"Last run {_when(run['last'])}" if run.get("last") else "Not run yet"
            )
        )
    )
    full = f"; paused until fewer than {one['max_open']} wait" if waiting >= one["max_open"] else ""
    problem = f'<p class="problem">{escape(run["error"])}</p>' if run.get("error") else ""
    buttons = (
        _button("Run Now", "run", id=one["id"])
        + f'<button type="button" data-edit="{escape(json.dumps(one))}">Edit</button>'
        + _button("Resume" if not one["on"] else "Pause", "edit", id=one["id"], on="" if one["on"] else "yes")
        + _button("Remove", "remove", sure="Remove", id=one["id"])
    )
    return (
        f'<li data-task="{escape(one["id"])}"><h3>{escape(one["ask"])}</h3>'
        f"<p>{escape(', '.join(one['repos']))}, every {days}, {OUTPUTS[one['output']]}, {waiting} of "
        f'{one["max_open"]} waiting. {escape(when)}{full}</p>{problem}<p class="calls">{buttons}</p></li>'
    )


def recurring_html(tasks: list[Task], items: list[Item], runs: dict[str, Run], alive: set[str]) -> str:
    by_id = {one["id"]: one for one in tasks}
    waiting = [one for one in items if one["state"] == "new"]
    found = "".join(_item(one, by_id.get(one["task"])) for one in waiting)
    listed = "".join(
        _task(one, runs.get(one["id"], {}), sum(x["task"] == one["id"] for x in waiting), one["id"] in alive)
        for one in tasks
    )
    return (
        f'<div><h3>Waiting for You ({len(waiting)})</h3><ul>{found or "<li>Nothing waits for you</li>"}</ul>'
        f'<h3>Tasks</h3><ul>{listed or "<li>No tasks yet. Add one below.</li>"}</ul></div>'
    )


def finished_html(tasks: list[Finished]) -> str:
    rows = []
    for t in tasks:
        result = "Merged" if t["reason"] == MERGED else "Closed Without Merge"
        mrs = "".join(f"<div>{link(name, url)}</div>" for name, url in t["mrs"].items())
        rows.append(
            _row(
                (
                    _when(t["at"]),
                    link(t["key"], t["url"]),
                    escape(t["title"]),
                    escape(t["priority"]),
                    escape(", ".join(t["repos"])),
                    mrs,
                    result,
                ),
                t["at"],
                t["rank"],
                t["repos"],
                result,
            )
        )
    return f"<table><tbody>{''.join(rows)}</tbody></table>"


def amount(n: int) -> str:
    """300, 4,000, 50K or 2M."""
    if n >= 1_000_000:
        return f"{round(n / 1_000_000, 1):,g}M"
    return f"{round(n / 1000, 1):g}K" if n >= 10_000 else f"{n:,}"


def bars(model: Model) -> list[tuple[ModelLimit, int]]:
    """(limit, what is left of it) for the dashboard: each percentage, and the closest of the others to running out."""
    known = [(one, one["left"]) for one in model["limits"] if one["left"] is not None]
    counted = [found for found in known if not found[0].get("percent")]
    return [found for found in known if found[0].get("percent")] + sorted(
        counted, key=lambda found: found[1] / found[0]["limit"]
    )[:1]


def left_of(one: ModelLimit, left: int) -> str:
    if one.get("percent"):
        return f"{left}% of {one['unit']} left"
    return f"{amount(left)} of {amount(one['limit'])} {one['unit']} left"


def meter(one: ModelLimit, left: int) -> str:
    limit = one["limit"]
    return f'<meter max="{limit}" low="{limit / 5}" high="{limit / 2}" optimum="{limit}" value="{left}"></meter>'


def _limit_cell(one: ModelLimit | None) -> str:
    if not one:
        return '<td data-sort="-1"></td>'
    left, rate = one["left"], f" per {escape(one['per'])}" if one["per"] else ""
    if left is None:
        return f'<td data-sort="{one["limit"]}">{amount(one["limit"])}{rate}</td>'
    if one.get("percent"):
        resets = one.get("resets", 0)
        when = f"<p>Resets {time.strftime('%a %H:%M', time.localtime(resets))}</p>" if resets else ""
        return f'<td data-sort="{left}">{meter(one, left)} {left}% left{when}</td>'
    return f'<td data-sort="{left}">{meter(one, left)} {amount(left)} of {amount(one["limit"])}{rate}</td>'


def reported(at: float, now: float) -> str:
    spent = age(now - at)
    return f"Reported {'just now' if spent == 'now' else f'{spent} ago'}"


def models_html(models: list[Model], at: float, now: float) -> str:
    """A column for each thing the provider limits, so requests, tokens or both."""
    units = list(dict.fromkeys(one["unit"] for m in models for one in m["limits"]))
    heads = "".join(
        f'<th><button type="button">{escape(name)}</button></th>' for name in ("Model", *map(str.title, units))
    )
    rows = []
    for m in models:
        about = [m["model"]] if m["name"] != m["model"] else []
        about += [f"Shares its limits with {', '.join(m['shares'])}"] if m["shares"] else []
        about += [reported(m["at"], now)] if "at" in m else []
        about += [m["note"]] if "note" in m else []
        limits = {one["unit"]: one for one in m["limits"]}
        rows.append(
            f'<tr><td data-sort="{escape(m["name"])}"><b>{escape(m["name"])}</b>'
            + "".join(f"<p>{escape(line)}</p>" for line in about)
            + "</td>"
            + "".join(_limit_cell(limits.get(unit)) for unit in units)
            + "</tr>"
        )
    return (
        f'<table data-asked="{reported(at, now) if at else ""}"><thead><tr>{heads}</tr></thead>'
        f"<tbody>{''.join(rows)}</tbody></table>"
    )
