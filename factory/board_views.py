"""What the served page shows besides the cards: a ticket's full context, the ready tickets and the completed ones.

Each is a piece of HTML with everything from outside escaped. A context holds
the whole conversation, which no check has read: show it to a person only.
"""

import json
import time
from html import escape
from pathlib import Path
from typing import NamedTuple

from factory.latest import Message

DOCUMENTS = {"SPEC.md": "Plan", "DESIGN.md": "Design", "STATE.md": "Where the work stands"}
UNRANKED = 1000


class Context(NamedTuple):
    heading: str
    note: str
    url: str
    mrs: list[tuple[str, str]]
    documents: dict[str, str]
    talk: list[tuple[str, Message]]
    approve: bool
    closed_to: str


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


def finished(state: Path) -> list[dict]:
    """Every ticket that was closed while the factory tracked it, the newest first."""
    found = {}
    for folder in ("cleanup", "done"):
        for path in (state / folder).glob("[!.]*.json"):
            try:
                task = json.loads(path.read_text())
                found[path.stem] = {"key": path.stem, "at": float(task["at"]), "title": str(task.get("title", "")),
                                    "url": str(task.get("url", "")), "repos": list(task.get("repos", [])),
                                    "merged": task["reason"] == "merged and closed", "mrs": dict(task["mrs"]),
                                    "priority": str(task.get("priority", "")), "rank": task.get("rank", UNRANKED)}
            except (OSError, ValueError, TypeError, KeyError):
                continue
    return sorted(found.values(), key=lambda t: -t["at"])


def _row(cells: tuple[str, ...], at: float, rank: int, repos: list[str], result: str = "") -> str:
    data = f'data-at="{at}" data-rank="{rank}" data-repo="{escape("|".join(repos))}" data-result="{result}"'
    return f"<tr {data}>" + "".join(f"<td>{cell}</td>" for cell in cells) + "</tr>"


def ready_html(tickets: list[dict], at: float, problems: dict[str, str]) -> str:
    rows = []
    for t in tickets:
        key, created, repos = t["key"], t.get("created", 0), t.get("repos", [])
        claim = f'<button type="button" data-claim="{escape(key)}">Claim</button>'
        problem = f'<p class="problem">{escape(problems[key])}</p>' if key in problems else ""
        rows.append(_row((_when(created) if created else "", link(key, t.get("url", "")), escape(t["title"]) + problem,
                          escape(t["priority"]), escape(", ".join(repos)), escape(t.get("status", "")), claim),
                         created, t.get("rank", UNRANKED), repos))
    return f"<table data-at=\"{at}\"><tbody>{''.join(rows)}</tbody></table>"


def finished_html(tasks: list[dict]) -> str:
    rows = []
    for t in tasks:
        result = "Merged" if t["merged"] else "Closed Without Merge"
        mrs = "".join(f"<div>{link(name, url)}</div>" for name, url in t["mrs"].items())
        rows.append(_row((_when(t["at"]), link(t["key"], t["url"]), escape(t["title"]), escape(t["priority"]),
                          escape(", ".join(t["repos"])), mrs, result), t["at"], t["rank"], t["repos"], result))
    return f"<table><tbody>{''.join(rows)}</tbody></table>"
