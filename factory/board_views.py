"""What the served page shows besides the cards: a ticket's context, the ready and completed tickets, and the models.

Each is a piece of HTML with everything from outside escaped. A context holds
the whole conversation, which no check has read: show it to a person only.
"""

import time
from html import escape
from typing import NamedTuple

from factory.latest import Message
from factory.store import Finished, Model, ModelLimit, Waiting

DOCUMENTS = {"SPEC.md": "Plan", "DESIGN.md": "Design", "STATE.md": "Where the work stands"}
MERGED = "merged and closed"


class Context(NamedTuple):
    heading: str
    note: str
    url: str
    mrs: list[tuple[str, str]]
    documents: dict[str, str]
    talk: list[tuple[str, Message]]
    approve: bool
    closed_to: str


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


def context_html(c: Context) -> str:
    links = [link("Open the Ticket", c.url)] if c.url else []
    links += [link(name, url) for name, url in c.mrs]
    documents = "".join(f'<details{"" if name == "STATE.md" else " open"}><summary>{DOCUMENTS[name]}</summary>'
                        f"<pre>{escape(text)}</pre></details>" for name, text in c.documents.items())
    talk = "".join(f'<div class="turn" data-who="{escape(who)}"><p><b>{escape(who)}</b> {_when(message.at)}</p>'
                   f"<pre>{escape(message.text)}</pre></div>" for who, message in c.talk)
    return (f'<div class="context" data-approve="{"yes" if c.approve else ""}" data-closed="{escape(c.closed_to)}">'
            f"<h2>{escape(c.heading)}</h2><p>{escape(c.note)}</p><p class=\"links\">{' '.join(links)}</p>{documents}"
            f"<h3>Conversation</h3>{talk or '<p>This machine has no log of its conversation.</p>'}</div>")


def _row(cells: tuple[str, ...], at: float, rank: int, repos: list[str], result: str = "") -> str:
    data = f'data-at="{at}" data-rank="{rank}" data-repo="{escape("|".join(repos))}" data-result="{result}"'
    return f"<tr {data}>" + "".join(f"<td>{cell}</td>" for cell in cells) + "</tr>"


def ready_html(tickets: list[Waiting], at: float, problems: dict[str, str]) -> str:
    rows = []
    for t in tickets:
        key, created, repos = t["key"], t["created"], t["repos"]
        claim = f'<button type="button" data-claim="{escape(key)}">Claim</button>'
        problem = f'<p class="problem">{escape(problems[key])}</p>' if key in problems else ""
        rows.append(_row((_when(created) if created else "", link(key, t["url"]), escape(t["title"]) + problem,
                          escape(t["priority"]), escape(", ".join(repos)), escape(t["status"]), claim),
                         created, t["rank"], repos))
    return f"<table data-at=\"{at}\"><tbody>{''.join(rows)}</tbody></table>"


def finished_html(tasks: list[Finished]) -> str:
    rows = []
    for t in tasks:
        result = "Merged" if t["reason"] == MERGED else "Closed Without Merge"
        mrs = "".join(f"<div>{link(name, url)}</div>" for name, url in t["mrs"].items())
        rows.append(_row((_when(t["at"]), link(t["key"], t["url"]), escape(t["title"]), escape(t["priority"]),
                          escape(", ".join(t["repos"])), mrs, result), t["at"], t["rank"], t["repos"], result))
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
        counted, key=lambda found: found[1] / found[0]["limit"])[:1]


def left_of(one: ModelLimit, left: int) -> str:
    if one.get("percent"):
        return f"{left}% of {one['unit']} left"
    return f"{amount(left)} of {amount(one['limit'])} {one['unit']} left"


def meter(one: ModelLimit, left: int) -> str:
    limit = one["limit"]
    return (f'<meter max="{limit}" low="{limit / 5}" high="{limit / 2}" optimum="{limit}" value="{left}"></meter>')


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
    heads = "".join(f'<th><button type="button">{escape(name)}</button></th>'
                    for name in ("Model", *map(str.title, units)))
    rows = []
    for m in models:
        about = [m["model"]] if m["name"] != m["model"] else []
        about += [f"Shares its limits with {', '.join(m['shares'])}"] if m["shares"] else []
        about += [reported(m["at"], now)] if "at" in m else []
        about += [m["note"]] if "note" in m else []
        limits = {one["unit"]: one for one in m["limits"]}
        rows.append(f'<tr><td data-sort="{escape(m["name"])}"><b>{escape(m["name"])}</b>'
                    + "".join(f"<p>{escape(line)}</p>" for line in about) + "</td>"
                    + "".join(_limit_cell(limits.get(unit)) for unit in units) + "</tr>")
    return (f'<table data-asked="{reported(at, now) if at else ""}"><thead><tr>{heads}</tr></thead>'
            f"<tbody>{''.join(rows)}</tbody></table>")
