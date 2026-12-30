"""The kit's skills that a task's text names, shown as tags on the page.

A skill's name in small letters counts when it can't be an ordinary word (`unslop`, or a hyphenated name outside
`EVERYDAY`). Any other name counts only when the text says it is a skill: written as `/name` or in backticks, beside
the word "skill", or as an item of a list that "skills ...:" introduces.

The patterns are read by Python here and by the page's JavaScript for the box a task is typed in, so they keep to
what both understand.
"""

import functools
import json
import re
from html import escape
from pathlib import Path

SKILLS = Path(__file__).resolve().parent.parent / ".claude" / "skills"
COINED = frozenset({"unslop"})
EVERYDAY = frozenset({"codebase-design", "flow-diagram", "multi-repo", "rate-limit", "shift-left", "type-safety"})


def _description(text: str) -> str:
    """The first sentence of the description in a SKILL.md's front matter."""
    lines = text.split("---\n", 2)[1].splitlines()
    at = next(n for n, line in enumerate(lines) if line.startswith("description:"))
    said = lines[at].partition(":")[2].strip()
    if said[:1] in (">", "|"):
        said = ""
    for line in lines[at + 1 :]:
        if not line.startswith(" "):
            break
        said += f" {line.strip()}"
    said = said.strip().strip("\"'").replace("`", "")
    return re.split(r"(?<=[.!?]) (?=[A-Z])", said)[0]


@functools.cache
def skills() -> dict[str, str]:
    """Each skill of the kit, and what a tag says about it."""
    return {
        path.parent.name: f"A skill of the factory: {_description(path.read_text())}"
        for path in sorted(SKILLS.glob("*/SKILL.md"))
    }


@functools.cache
def patterns() -> dict:
    """`name` finds any skill's name. It counts inside a match of `spans`, or as the group of `item` in a `list`."""
    names = sorted(skills(), key=len, reverse=True)
    one = f"(?:{'|'.join(names)})"
    alone = "|".join(name for name in names if name in COINED or ("-" in name and name not in EVERYDAY))
    start, end = r"(?<![\w/.`-])", r"(?![\w/-]|\.\w)"
    written = f"[`/]?{one}`?"
    then = r"(?:\s*,\s*(?:(?:and|or)\s+)?|\s+(?:and|or)\s+)"
    listed = f"(?:{written}{then})*{written}"
    before = r"(?<![\w/.-])"
    return {
        "name": f"`({'|'.join(names)})`|{start}/?({'|'.join(names)}){end}",
        "spans": [
            f"`{one}`",
            f"{start}/{one}{end}",
            f"{start}(?:{alone}){end}",
            rf"{before}{listed}\s+skill\b",
            rf"{before}(?:{written}{then})+{written}\s+skills\b",
            rf"\b[Tt]he skills?\s+{listed}(?![\w-])",
        ],
        "list": r"\b[Ss]kills\b[^.!?:]*:(?:[^.!?]|[.!?](?=\S))*",
        "item": rf"(?::|,|\b(?:and|or))\s*(?:(?:and|or)\s+)?({written})(?=\s+(?:to|for|and|or)\b|\s*[,;.)]|\s*$)",
    }


def mentions(text: str) -> list[tuple[int, int, str]]:
    """(start, end, skill) for each place where the text means a skill of the kit."""
    if not skills():
        return []
    found = patterns()
    allowed = [hit.span() for pattern in found["spans"] for hit in re.finditer(pattern, text)]
    for part in re.finditer(found["list"], text):
        allowed += [
            (part.start() + hit.start(1), part.start() + hit.end(1)) for hit in re.finditer(found["item"], part.group())
        ]
    return [
        (hit.start(), hit.end(), hit.group(1) or hit.group(2))
        for hit in re.finditer(found["name"], text)
        if any(start <= hit.start() and hit.end() <= end for start, end in allowed)
    ]


def tag(name: str) -> str:
    return f'<span class="skill" title="{escape(skills()[name])}">{escape(name)}</span>'


def tagged(text: str, most: int | None = None) -> tuple[str, set[str]]:
    """The text as HTML with its skills as tags, and which those are.

    Text longer than `most` is cut there, or before a skill's name that the cut would break.
    """
    found = mentions(text)
    end, more = len(text), ""
    if most is not None and len(text) > most:
        end = next((start for start, stop, _ in found if start < most < stop), most)
        end, more = len(text[:end].rstrip()), "\u2026"
    parts, at, shown = [], 0, set()
    for start, stop, name in found:
        if stop > end:
            break
        parts += [escape(text[at:start]), tag(name)]
        shown.add(name)
        at = stop
    return "".join(parts) + escape(text[at:end]) + more, shown


def page_data() -> str:
    """What the page's script needs to tag the text of the box a task is typed in."""
    return json.dumps({**patterns(), "skills": skills()})
