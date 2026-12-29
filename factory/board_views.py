"""What the served page shows besides the cards: a ticket's context, the ready and completed tickets, and the models.

Each is a piece of HTML with everything from outside escaped. A context holds
the whole conversation, which no check has read: show it to a person only.
"""

import json
import re
import time
from collections.abc import Mapping, Sequence
from datetime import datetime
from functools import lru_cache
from html import escape
from itertools import chain, groupby
from typing import NamedTuple

from factory import skill_tags
from factory.catalog import Offered
from factory.latest import Message
from factory.recurring import LABEL_CHARS, OUTPUTS, Item, Run, Task, describe, next_run
from factory.store import MERGED, MERGED_OPEN, Finished, Model, ModelLimit, Waiting

DOCUMENTS = {"SPEC.md": "Plan", "DESIGN.md": "Design", "STATE.md": "Where the work stands"}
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
    "review_changes": "Told the agent what the review changed.",
    "fields": "Told the agent to fix the fields of STATE.md.",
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
    doing: tuple[str, Message] | None = None
    models: Sequence[str] = ()


def age(seconds: float) -> str:
    for size, unit in ((86400, "d"), (3600, "h"), (60, "m")):
        if seconds >= size:
            return f"{int(seconds // size)}{unit}"
    return "now"


def link(text: str, url: str, hot: str = "") -> str:
    if not url.startswith(("http://", "https://")):
        return escape(text)
    key = f' data-hot="{hot}"' if hot else ""
    return f'<a href="{escape(url)}" target="_blank" rel="noopener noreferrer"{key}>{escape(text)}</a>'


def _when(at: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(at))


def _line(text: str) -> str:
    mark, _, rest = text.partition(" ")
    if rest and mark in ("#", "##", "###", "####"):
        return f"<h4>{escape(rest)}</h4>"
    if rest and mark in ("-", "*"):
        return f'<p class="item">{escape(rest)}</p>'
    return f"<p>{escape(text)}</p>" if text.strip() else ""


def prose(text: str) -> str:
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


def _clock(at: float) -> str:
    return time.strftime("%H:%M", time.localtime(at))


def _day(at: float) -> str:
    moment = time.localtime(at)
    return f"{time.strftime('%A, %B', moment)} {moment.tm_mday}, {moment.tm_year}"


def _steps(who: str, steps: list[Message], doing: tuple[str, Message] | None) -> str:
    """Steps in a row, folded. The fold's line names the step the agent is on."""
    first, last = steps[0].at, steps[-1].at
    on = f", doing now: {doing[1].text}" if doing and doing[0] == who and doing[1] in steps else ""
    count = "1 Step" if len(steps) == 1 else f"{len(steps)} Steps"
    span = _clock(first) if _clock(first) == _clock(last) else f"{_clock(first)} to {_clock(last)}"
    rows = "".join(f"<li><span>{_clock(step.at)}</span><p>{escape(step.text)}</p></li>" for step in steps)
    return (
        f'<details class="steps" data-key="steps {escape(who)} {first}">'
        f"<summary><p>{escape(f'{who}: {count}{on}')}</p><span>{span}</span></summary><ul>{rows}</ul></details>"
    )


@lru_cache(maxsize=8)
def _talk(turns: tuple[tuple[str, Message], ...], doing: tuple[str, Message] | None = None) -> str:
    """The conversation by day. Messages soon after another by the same speaker share its heading.

    Cached, because the open page asks again every few seconds and a long one takes a while to build.
    """
    parts, day, last, at = [], "", "", 0.0
    told = [_told(message) if who == "Factory" else [(who, message)] for who, message in turns]
    ordered = sorted(chain.from_iterable(told), key=lambda turn: turn[1].at)
    for (who, stepped, today), group in groupby(ordered, lambda turn: (turn[0], turn[1].step, _day(turn[1].at))):
        if today != day:
            parts.append(f'<p class="day">{today}</p>')
            day, last = today, ""
        messages = [message for _, message in group]
        if stepped:
            parts.append(_steps(who, messages, doing))
            last = ""
            continue
        for message in messages:
            head = f"<p><b>{escape(who)}</b><span>{_clock(message.at)}</span></p>"
            if who == last != "Factory" and message.at - at < SAME_TURN_SECONDS:
                head = ""
            parts.append(f'<div class="turn" data-who="{escape(who)}">{head}<pre>{escape(message.text)}</pre></div>')
            last, at = who, message.at
    return "".join(parts)


def talk_html(turns: tuple[tuple[str, Message], ...]) -> str:
    """A conversation that isn't a ticket's, shown as a ticket's is."""
    return _talk(turns)


def context_html(c: Context) -> str:
    links = [link("Open the Ticket", c.url)] if c.url else []
    links += [link(name, url) for name, url in c.mrs]
    documents = "".join(
        f'<details data-key="{name}"{"" if name == "STATE.md" else " open"}><summary>{DOCUMENTS[name]}</summary>'
        f"<div>{prose(text)}</div></details>"
        for name, text in c.documents.items()
    )
    said = _talk(tuple(c.talk), c.doing)
    label = f'<p class="tag">{escape(c.label)}</p>' if c.label else ""
    models = f"<p>Models: {escape('; '.join(c.models))}</p>" if c.models else ""
    return (
        f'<div class="context" data-approve="{"yes" if c.approve else ""}" '
        f'data-closed="{escape(c.closed_to)}" data-kind="{c.kind}" data-heading="{escape(c.heading)}">'
        f"{label}<p>{escape(c.note)}</p><p class=\"links\">{''.join(links)}</p>{models}{documents}"
        f"<h3>Conversation</h3>{said or '<p>This machine has no log of its conversation.</p>'}</div>"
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


CODE = re.compile(r"```(?:[\w+-]*\n)?(.*?)```|`([^`\n]+)`", re.DOTALL)


def _marked(text: str) -> str:
    return CODE.sub(lambda found: f"<code>{found[1] if found[1] is not None else found[2]}</code>", escape(text))


def _button(text: str, do: str, sure: str = "", **given: str) -> str:
    request = escape(json.dumps({"do": do, **given}))
    ask = f' data-sure="{escape(sure)}"' if sure else ""
    return f'<button type="button" data-recur="{request}"{ask}>{escape(text)}</button>'


def _edit(what: str, given: object) -> str:
    return f'<button type="button" data-{what}="{escape(json.dumps(given))}">Edit</button>'


def _item(one: Item, task: Task | None) -> str:
    built = one.get("branch", "")
    where = link("Compare Branch", one.get("compare", ""))
    state = (
        f'<p class="links">{where} <span>{escape(built)}</span></p><p class="note">It\'s built and can\'t be'
        " edited.</p>"
        if built
        else ""
    )
    if not built and task and task["output"] != "suggest" and not one.get("ticket"):
        state = (
            '<p class="problem">Its branch could not be built: ' + escape(one.get("error", "")) + "</p>"
            if one.get("error")
            else "<p>Its branch is waiting to be built.</p>"
        )
    if one.get("things") and task and task["output"] == "draft_mr" and not one.get("ticket"):
        state += "<p>It waits for you: making its ticket first looks for one that exists.</p>"
    name = one["id"]
    buttons = [
        _button("Make MR" if built else "Make Ticket + MR", "ticket", item=name, **{"as": "mr"}),
        "" if built else _button("Make Ticket + Branch", "ticket", item=name, **{"as": "branch"}),
        "" if built else _edit("reword", {"item": name, "title": one["title"], "plan": one["plan"]}),
        (
            _button("Delete Branch", "dismiss", sure="Delete Branch", item=name)
            if built
            else _button("Dismiss", "dismiss", item=name)
        ),
    ]
    if one.get("ticket"):
        state = f"<p>Ticket {escape(one['ticket'])} is being made. This can't be edited now.</p>"
        buttons = [_button("Try Again", "ticket", item=name, **{"as": "mr"})]
    source = f"From {_named(task)[0]}" if task else "From a removed task"
    if one.get("trouble"):
        source = f"From {escape(one.get('source', 'Rough Tickets'))}"
    elif one["task"] == "kit":
        source = "From Performance"
    return (
        f'<li data-thing="{escape(name)}"'
        f' data-item="{escape(name)}"><h3>{escape(one["title"])}<span>{escape(one["repo"])}</span></h3><p'
        f' class="note">{source}</p><p>{_marked(one["plan"])}</p>{state}<p'
        f' class="calls">{"".join(buttons)}</p></li>'
    )


def _named(task: Task) -> tuple[str, set[str]]:
    """What a task is called, with its skills as tags, and which those are."""
    if task["name"]:
        return skill_tags.tagged(task["name"])
    return skill_tags.tagged(" ".join(task["ask"].split()), LABEL_CHARS)


def _asked(task: Task, shown: set[str]) -> str:
    """The skills a task asks for that its heading doesn't show."""
    named = dict.fromkeys(name for _, _, name in skill_tags.mentions(task["ask"]) if name not in shown)
    return f'<p class="skills">{"".join(map(skill_tags.tag, named))}</p>' if named else ""


def _last(run: Run) -> str:
    if run.get("error"):
        when = f" {_when(run['failed_at'])}" if "failed_at" in run else ""
        return f'<p class="problem">Last run{when} failed: {escape(run["error"])}</p>'
    if not run.get("last"):
        return "<p>Not run yet</p>"
    found = run.get("found")
    what = "" if found is None else f": found {found or 'nothing'}"
    return f"<p>Last run {_when(run['last'])}{what}</p>"


def _coming(one: Task, run: Run, waiting: int, alive: bool, now: float) -> str:
    if alive:
        return "Running now"
    if not one["on"]:
        return "Paused"
    if waiting >= one["max_open"]:
        return "Holding until fewer finds wait"
    at = now if run.get("now") else next_run(one, run)
    if at is None:
        return ""
    at = max(at, run.get("retry_at", 0))
    return "Next run when an agent is free" if at <= now else f"Next run {_when(at)}"


def _task(one: Task, run: Run, waiting: int, alive: bool, now: float) -> str:
    facts = f"{describe(one['schedule'])} · {OUTPUTS[one['output']]} · {waiting} of {one['max_open']} waiting"
    coming = _coming(one, run, waiting, alive, now)
    buttons = (
        _button("Run Now", "run", id=one["id"])
        + _edit("edit", one)
        + _button("Resume" if not one["on"] else "Pause", "edit", id=one["id"], on="" if one["on"] else "yes")
        + _button("Remove", "remove", sure="Remove", id=one["id"])
    )
    heading, shown = _named(one)
    return (
        f'<li data-task="{escape(one["id"])}"><h3><bdi>{heading}</bdi><span>{escape(", ".join(one["repos"]))}</span>'
        f"</h3>{_asked(one, shown)}<p>{escape(facts)}</p>{_last(run)}"
        + (f"<p>{coming}</p>" if coming else "")
        + f'<p class="calls">{buttons}</p></li>'
    )


def recurring_html(
    tasks: list[Task],
    items: list[Item],
    runs: dict[str, Run],
    alive: set[str],
    repos: frozenset[str],
    now: float,
) -> str:
    by_id = {one["id"]: one for one in tasks}
    waiting = [one for one in items if one["state"] == "new"]
    found = "".join(_item(one, by_id.get(one["task"])) for one in waiting)
    listed = "".join(
        _task(one, runs.get(one["id"], {}), sum(x["task"] == one["id"] for x in waiting), one["id"] in alive, now)
        for one in tasks
    )
    return (
        f'<div data-repos="{escape(json.dumps(sorted(repos)))}"><h3>Waiting for You ({len(waiting)})</h3>'
        f"<ul>{found or '<li>Nothing waits for you</li>'}</ul>"
        f"<h3>Tasks</h3><ul>{listed or '<li>No tasks yet.</li>'}</ul></div>"
    )


def finished_html(tasks: list[Finished]) -> str:
    rows = []
    for t in tasks:
        result = "Merged" if t["reason"] in (MERGED, MERGED_OPEN) else "Closed Without Merge"
        mrs = "".join(f"<div>{link(name, url)}</div>" for name, url in t["mrs"].items())
        mrs += "".join(f"<p>{escape(one)}</p>" for one in t.get("models", []))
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


def _cell(text: str) -> str:
    return f'<td data-sort="{escape(text)}">{escape(text)}</td>'


def models_html(
    models: list[Model], at: float, now: float, offered: Sequence[Offered] = (), defaults: Mapping[str, str] = {}
) -> str:
    """Every model that can be used, and a column for each thing the provider limits, so requests, tokens or both."""
    units = list(dict.fromkeys(one["unit"] for m in models for one in m["limits"]))
    known = {one["model"]: one for one in offered}
    limited = {m["model"] for m in models}
    models = models + [
        Model(model=one["model"], name=one["name"], chosen=False, shares=[], limits=[])
        for one in offered
        if one["model"] not in limited
    ]
    titles = [
        "Model",
        *(["Default For"] if defaults else []),
        *(["Efforts"] if offered else []),
        *map(str.title, units),
    ]
    heads = "".join(f'<th><button type="button">{escape(name)}</button></th>' for name in titles)
    rows = []
    for m in models:
        about = [m["model"]] if m["name"] != m["model"] else []
        about += [f"Shares its limits with {', '.join(m['shares'])}"] if m["shares"] else []
        about += [reported(m["at"], now)] if "at" in m else []
        about += [m["note"]] if "note" in m else []
        limits = {one["unit"]: one for one in m["limits"]}
        efforts = known[m["model"]].get("efforts") if m["model"] in known else None
        rows.append(
            f'<tr><td data-sort="{escape(m["name"])}"><b>{escape(m["name"])}</b>'
            + "".join(f"<p>{escape(line)}</p>" for line in about)
            + "</td>"
            + (_cell(defaults.get(m["model"], "")) if defaults else "")
            + (_cell("" if efforts is None else ", ".join(efforts) or "None") if offered else "")
            + "".join(_limit_cell(limits.get(unit)) for unit in units)
            + "</tr>"
        )
    return (
        f'<table data-asked="{reported(at, now) if at else ""}"><thead><tr>{heads}</tr></thead>'
        f"<tbody>{''.join(rows)}</tbody></table>"
    )
