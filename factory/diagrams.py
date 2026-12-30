"""The diagrams of a plan and its tickets: Mermaid text, which the board draws as it does any other on its pages."""

import re
from typing import TypedDict

KINDS = ("architecture", "flow")
TITLE_CHARS = 80
TEXT_CHARS = 4_000
MOST_OF_TICKET = 4
MOST_OF_PROJECT = 6
MARKS = ("new", "changed")
STYLES = {"new": "stroke:#1a7f37,stroke-width:3px", "changed": "stroke:#bf8700,stroke-width:3px,stroke-dasharray:5 3"}


class Diagram(TypedDict):
    kind: str
    title: str
    text: str


def cleaned(given: object, most: int) -> list[Diagram]:
    """The diagrams as they were sent, cut to size. One that can't be drawn stays: a person may be typing it."""
    found = []
    for one in given if isinstance(given, list) else []:
        if not isinstance(one, dict) or one.get("kind") not in KINDS:
            continue
        title, text = one.get("title"), one.get("text")
        title = " ".join(title.split())[:TITLE_CHARS] if isinstance(title, str) else ""
        text = text.replace("\r\n", "\n")[:TEXT_CHARS] if isinstance(text, str) else ""
        found.append(Diagram(kind=one["kind"], title=title, text=text))
    return found[:most]


def answered(given: object, most: int) -> list[Diagram]:
    """Those of an agent's answer that have any text. One that Mermaid can't draw stays, and the board says so."""
    sent = given if isinstance(given, list) else []
    fit = [one for one in sent if isinstance(one, dict) and isinstance(one.get("text"), str) and one["text"].strip()]
    return cleaned(fit, most)


def _block(text: str) -> str:
    """A Mermaid code block, with the colors of new and changed parts spelled out."""
    lines = text.strip().splitlines()
    used = "\n".join(lines)
    lines += [
        f"classDef {mark} {STYLES[mark]}"
        for mark in MARKS
        if re.search(rf":::{mark}\b|^[^\S\n]*class[^\S\n].*[^\S\n]{mark};?[^\S\n]*$", used, re.M)
        and f"classDef {mark} " not in used
    ]
    fence = "`" * max([3, *(len(run) + 1 for run in re.findall(r"`{3,}", used))])
    return "\n".join([f"{fence}mermaid", *lines, fence])


def shown(text: str) -> str:
    """The Markdown the board renders for one diagram."""
    return _block(text) if text.strip() else "No text yet."


def markdown(found: list[Diagram]) -> str:
    """Code blocks for a ticket's text."""
    blocks = [
        "\n".join([f"### {one['title'] or one['kind'].capitalize()}", "", _block(one["text"])])
        for one in found
        if one["text"].strip()
    ]
    return "\n\n".join(["## Diagrams", *blocks]) if blocks else ""
