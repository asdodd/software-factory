"""The diagrams of a plan: the part of Mermaid the board draws itself, as SVG.

A plan and its tickets hold them as text. What can be drawn here is also what Mermaid can draw, so a ticket's code
block shows the same picture on GitHub and GitLab. Anything else is not drawn, and shown as its text.
"""

import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from functools import lru_cache
from html import escape
from typing import NamedTuple, TypedDict
from unicodedata import east_asian_width

KINDS = ("architecture", "flow")
TITLE_CHARS = 80
TEXT_CHARS = 4_000
MOST_NODES = 40
MOST_EDGES = 60
MOST_GROUPS = 12
MOST_OF_TICKET = 4
MOST_OF_PROJECT = 6
MARKS = ("new", "changed")
STYLES = {"new": "stroke:#1a7f37,stroke-width:3px", "changed": "stroke:#bf8700,stroke-width:3px,stroke-dasharray:5 3"}
RESERVED = frozenset({"end", "graph", "flowchart", "subgraph", "class", "classDef", "click", "style", "linkStyle"})

_PLAIN = r'[^"\[\](){}|]'
_HEAD = re.compile(r"flowchart\s+(LR|TD)")
_NODE = re.compile(
    rf'\s*([A-Za-z0-9_]+)(?:\[(?:"([^"]*)"|({_PLAIN}+))\]|\((?:"([^"]*)"|({_PLAIN}+))\)'
    rf'|\{{(?:"([^"]*)"|({_PLAIN}+))\}})?(?::::([A-Za-z]\w*))?'
)
_ARROW = re.compile(
    rf'\s*(?:-->(?:\s*\|(?:"([^"]*)"|({_PLAIN}*))\|)?|--\s+(?:"([^"]*)"|((?:(?!-->){_PLAIN})+?))\s+-->)'
)
_SUBGRAPH = re.compile(rf'subgraph\s+(?:([A-Za-z0-9_]+)\s*\[(?:"([^"]*)"|({_PLAIN}+))\]|"([^"]*)"|({_PLAIN}+))')
_CLASS = re.compile(r"class\s+([A-Za-z0-9_]+(?:\s*,\s*[A-Za-z0-9_]+)*)\s+([A-Za-z]\w*)")
_BREAK = re.compile(r"<br\s*/?>|\\n|\n")

LINE_HIGH, CHAR_WIDE, WRAP, LABEL_WRAP = 17, 7.5, 22, 18
PAD, GAP, RANK_GAP, HEAD, EDGE_ROOM = 12, 18, 44, 22, 46


class Diagram(TypedDict):
    kind: str
    title: str
    text: str


@dataclass
class Node:
    label: str
    shape: str = "box"
    group: int = 0
    mark: str = ""


class Edge(NamedTuple):
    first: str
    then: str
    label: str


@dataclass
class Graph:
    """Group 0 is the whole diagram. `parents` holds the group each subgraph is in, and `titles` its name."""

    across: bool
    nodes: dict[str, Node] = field(default_factory=dict)
    edges: list[Edge] = field(default_factory=list)
    titles: list[str] = field(default_factory=lambda: [""])
    parents: list[int] = field(default_factory=lambda: [0])


def _add_node(graph: Graph, found: re.Match, group: int) -> str:
    name = found[1]
    if name in RESERVED:
        raise ValueError(name)
    node = graph.nodes.setdefault(name, Node(name))
    for shape, at in (("box", 2), ("round", 4), ("diamond", 6)):
        label = found[at] if found[at] is not None else found[at + 1]
        if label is not None:
            node.shape, node.label = shape, label.strip()
    if found[8] in MARKS:
        node.mark = found[8]
    node.group = node.group or group
    return name


def _statement(graph: Graph, line: str, group: int) -> None:
    if not (found := _NODE.match(line)):
        raise ValueError(line)
    last, at = _add_node(graph, found, group), found.end()
    while line[at:].strip():
        if not (arrow := _ARROW.match(line, at)) or not (found := _NODE.match(line, arrow.end())):
            raise ValueError(line)
        name, at = _add_node(graph, found, group), found.end()
        graph.edges.append(Edge(last, name, next((one.strip() for one in arrow.groups() if one is not None), "")))
        last = name


def parse(text: str) -> Graph | None:
    """None for what can't be drawn: other syntax, nothing to show, or too much."""
    if len(text) > TEXT_CHARS:
        return None
    lines = [" ".join(line.split()).removesuffix(";").strip() for line in text.splitlines()]
    lines = [line for line in lines if line and not line.startswith("%%")]
    if not lines or not (head := _HEAD.fullmatch(lines[0])):
        return None
    graph, open_groups, names = Graph(across=head[1] == "LR"), [0], set()
    try:
        for line in lines[1:]:
            word = line.split(None, 1)[0]
            if word == "subgraph":
                if not (found := _SUBGRAPH.fullmatch(line)):
                    return None
                names.add(found[1] or (found[5] or "").strip())
                graph.titles.append(next(one.strip() for one in found.groups()[1:] + (found[1],) if one is not None))
                graph.parents.append(open_groups[-1])
                open_groups.append(len(graph.titles) - 1)
            elif line == "end":
                if len(open_groups) == 1:
                    return None
                open_groups.pop()
            elif word == "class":
                if not (found := _CLASS.fullmatch(line)):
                    return None
                for name in re.split(r"\s*,\s*", found[1]):
                    if name in graph.nodes and found[2] in MARKS:
                        graph.nodes[name].mark = found[2]
            elif word != "classDef":
                _statement(graph, line, open_groups[-1])
    except ValueError:
        return None
    too_much = len(graph.nodes) > MOST_NODES or len(graph.edges) > MOST_EDGES or len(graph.titles) > MOST_GROUPS + 1
    if len(open_groups) > 1 or too_much or not graph.nodes or names & graph.nodes.keys():
        return None
    return graph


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


def drawable(given: object, most: int) -> list[Diagram]:
    """Those of an agent's answer that can be drawn."""
    sent = given if isinstance(given, list) else []
    fit = [one for one in sent if isinstance(one, dict) and isinstance(one.get("text"), str)]
    return cleaned([one for one in fit if parse(one["text"].strip())], most)


def markdown(found: list[Diagram]) -> str:
    """Code blocks for a ticket's text, with the colors of new and changed parts spelled out for Mermaid."""
    blocks = []
    for one in found:
        lines = one["text"].strip().splitlines()
        if not lines:
            continue
        used = "\n".join(lines)
        lines += [
            f"classDef {mark} {STYLES[mark]}"
            for mark in MARKS
            if re.search(rf":::{mark}\b|^[^\S\n]*class[^\S\n].*[^\S\n]{mark};?[^\S\n]*$", used, re.M)
            and f"classDef {mark} " not in used
        ]
        fence = "`" * max([3, *(len(run) + 1 for run in re.findall(r"`{3,}", used))])
        title = one["title"] or one["kind"].capitalize()
        blocks.append("\n".join([f"### {title}", "", f"{fence}mermaid", *lines, fence]))
    return "\n\n".join(["## Diagrams", *blocks]) if blocks else ""


def _wide(text: str) -> float:
    return sum(2 if east_asian_width(char) in "WF" else 1 for char in text) * CHAR_WIDE


def _wrap(text: str, most: int) -> list[str]:
    lines = []
    for part in _BREAK.split(text):
        line = ""
        for word in part.split():
            while len(word) > most:
                lines += [line] if line else []
                lines, word, line = [*lines, word[:most]], word[most:], ""
            if line and len(line) + len(word) >= most:
                lines.append(line)
                line = ""
            line = f"{line} {word}" if line else word
        lines += [line] if line else []
    return lines or [""]


def _size(node: Node) -> tuple[float, float]:
    lines = _wrap(node.label, WRAP)
    wide, high = max(60.0, max(map(_wide, lines)) + 24), len(lines) * LINE_HIGH + 16.0
    return (wide * 1.4, high * 1.6) if node.shape == "diamond" else (wide, high)


def _ranks(graph: Graph) -> dict[str, int]:
    """How far along each node is: one more than the furthest that points at it. An arrow that closes a loop does
    not count."""
    after: dict[str, list[str]] = {name: [] for name in graph.nodes}
    for edge in graph.edges:
        after[edge.first].append(edge.then)
    seen: dict[str, bool] = {}
    done: list[str] = []
    back: set[tuple[str, str]] = set()

    def visit(name: str) -> None:
        seen[name] = True
        for then in after[name]:
            if seen.get(then):
                back.add((name, then))
            elif then not in seen:
                visit(then)
        seen[name] = False
        done.append(name)

    for name in graph.nodes:
        if name not in seen:
            visit(name)
    rank = dict.fromkeys(graph.nodes, 0)
    for name in reversed(done):
        for then in after[name]:
            if (name, then) not in back:
                rank[then] = max(rank[then], rank[name] + 1)
    return rank


class Box(NamedTuple):
    """Along the direction of the arrows (`at`, `long`) and across it (`side`, `deep`)."""

    at: float
    side: float
    long: float
    deep: float


def _layout(graph: Graph, rank: dict[str, int]) -> tuple[dict[str, Box], dict[int, Box]]:
    """Nodes in columns (LR) or rows (TD) by rank. Each subgraph has a band of its own across them, so no node that
    is not in it ends up inside its frame."""
    sizes = {name: _size(node) for name, node in graph.nodes.items()}
    long = {name: wide if graph.across else high for name, (wide, high) in sizes.items()}
    deep = {name: high if graph.across else wide for name, (wide, high) in sizes.items()}
    ranks = range(max(rank.values()) + 1)
    order: dict[str, float] = {}
    for level in ranks:
        here = [name for name in graph.nodes if rank[name] == level]
        wanted = {}
        for number, name in enumerate(here):
            before = [order[e.first] for e in graph.edges if e.then == name and e.first in order]
            wanted[name] = sum(before) / len(before) if before else number
        order |= {name: number for number, name in enumerate(sorted(here, key=wanted.__getitem__))}

    start: dict[int, float] = {}
    gap = float(RANK_GAP)
    for edge in graph.edges:
        if edge.label:
            lines = _wrap(edge.label, LABEL_WRAP)
            gap = max(gap, (max(map(_wide, lines)) if graph.across else len(lines) * LINE_HIGH) + 34)
    deepest = max(len(list(_up(graph, group))) for group in range(len(graph.titles)))
    at = PAD * deepest + (0 if graph.across else HEAD * deepest) + 8.0
    for level in ranks:
        start[level] = at
        at += max((long[name] for name in graph.nodes if rank[name] == level), default=0) + gap

    nodes: dict[str, Box] = {}
    bands: dict[int, tuple[float, float]] = {}
    widest = {level: max((long[n] for n in graph.nodes if rank[n] == level), default=0) for level in ranks}

    def place(group: int, side: float) -> float:
        top = side
        if group:
            side += PAD + (HEAD if graph.across else 0)
        own = {
            level: sorted(
                (n for n, node in graph.nodes.items() if node.group == group and rank[n] == level),
                key=order.__getitem__,
            )
            for level in ranks
        }
        stack = {level: sum(deep[n] for n in names) + GAP * max(0, len(names) - 1) for level, names in own.items()}
        high = max(stack.values())
        for level, names in own.items():
            down = side + (high - stack[level]) / 2
            for name in names:
                nodes[name] = Box(start[level] + (widest[level] - long[name]) / 2, down, long[name], deep[name])
                down += deep[name] + GAP
        side += high + (GAP if high else 0)
        for child in range(1, len(graph.titles)):
            if graph.parents[child] == group:
                side = place(child, side)
        if not group:
            return side
        least = 0 if graph.across else _wide(graph.titles[group]) + 20
        side = max(side - GAP + PAD, top + least)
        bands[group] = (top, side - top)
        return side + GAP

    place(0, 8.0)
    frames = {}
    for group, (side, size) in bands.items():
        inside = [nodes[n] for n, node in graph.nodes.items() if group in _up(graph, node.group)]
        if not inside:
            continue
        nest = 1 + max(
            len(list(_up(graph, node.group))) - len(list(_up(graph, group)))
            for node in graph.nodes.values()
            if group in _up(graph, node.group)
        )
        first = min(box.at for box in inside) - PAD * nest - (0 if graph.across else HEAD * nest)
        last = max(box.at + box.long for box in inside) + PAD * nest
        if graph.across:
            last = max(last, first + _wide(graph.titles[group]) + 20)
        frames[group] = Box(first, side, last - first, size)
    return nodes, frames


def _up(graph: Graph, group: int) -> Iterator[int]:
    """The group and those it is in, up to the whole diagram, which is left out."""
    while group:
        yield group
        group = graph.parents[group]


def _text(lines: list[str], x: float, y: float, name: str = "") -> str:
    """Centered on (x, y)."""
    top = y - (len(lines) - 1) * LINE_HIGH / 2
    spans = "".join(
        f'<tspan x="{x:.0f}" y="{top + number * LINE_HIGH:.0f}">{escape(line)}</tspan>'
        for number, line in enumerate(lines)
    )
    return f'<text class="{name}">{spans}</text>'


def _svg(graph: Graph, title: str) -> str:
    rank = _ranks(graph)
    nodes, frames = _layout(graph, rank)

    def point(at: float, side: float) -> tuple[float, float]:
        return (at, side) if graph.across else (side, at)

    def spot(at: float, side: float) -> str:
        x, y = point(at, side)
        return f"{x:.0f} {y:.0f}"

    boxes = [*nodes.values(), *frames.values()]
    far = max(box.at + box.long for box in boxes) + 10
    low = max(box.side + box.deep for box in boxes) + 10
    lines, labels = [], []
    for edge in graph.edges:
        a, b = nodes[edge.first], nodes[edge.then]
        if rank[edge.then] > rank[edge.first]:
            path = [(a.at + a.long, a.side + a.deep / 2), (b.at - 1, b.side + b.deep / 2)]
            half = (path[1][0] - path[0][0]) / 2
            path[1:1] = [(path[0][0] + half, path[0][1]), (path[1][0] - half, path[1][1])]
            tip = [(-8, -4), (0, 0), (-8, 4)]
        else:
            under = max(a.side + a.deep, b.side + b.deep) + EDGE_ROOM
            path = [(a.at + a.long * 0.7, a.side + a.deep), (a.at + a.long * 0.7, under)]
            path += [(b.at + b.long * 0.3, under), (b.at + b.long * 0.3, b.side + b.deep + 1)]
            tip = [(-4, 8), (0, 0), (4, 8)]
            low = max(low, under)
        start, *bend = path
        lines.append(f'<path class="edge" d="M{spot(*start)}C{",".join(spot(*one) for one in bend)}"/>')
        end = path[-1]
        head = " ".join(spot(end[0] + along, end[1] + side).replace(" ", ",") for along, side in tip)
        lines.append(f'<polygon class="tip" points="{head}"/>')
        if edge.label:
            middle = point(*((p + 3 * q + 3 * r + s) / 8 for p, q, r, s in zip(*path, strict=True)))
            said = _wrap(edge.label, LABEL_WRAP)
            wide, high = max(map(_wide, said)) + 8, len(said) * LINE_HIGH + 2.0
            labels.append(
                f'<rect class="label" x="{middle[0] - wide / 2:.0f}" y="{middle[1] - high / 2:.0f}"'
                f' width="{wide:.0f}" height="{high:.0f}" rx="3"/>{_text(said, *middle)}'
            )
    drawn = []
    for group, frame in sorted(frames.items()):
        x, y = point(frame.at, frame.side)
        wide, high = point(frame.long, frame.deep)
        drawn.append(
            f'<rect class="group" x="{x:.0f}" y="{y:.0f}" width="{wide:.0f}" height="{high:.0f}" rx="6"/>'
            f'<text class="head" x="{x + 10:.0f}" y="{y + 15:.0f}">{escape(graph.titles[group])}</text>'
        )
    drawn += lines
    for name, box in nodes.items():
        node = graph.nodes[name]
        x, y = point(box.at, box.side)
        wide, high = point(box.long, box.deep)
        if node.shape == "diamond":
            corners = ((x + wide / 2, y), (x + wide, y + high / 2), (x + wide / 2, y + high), (x, y + high / 2))
            shape = f'<polygon points="{" ".join(f"{a:.0f},{b:.0f}" for a, b in corners)}"/>'
        else:
            round_by = high / 2 if node.shape == "round" else 4
            shape = (
                f'<rect x="{x:.0f}" y="{y:.0f}" width="{wide:.0f}" height="{high:.0f}" rx="{min(round_by, 24):.0f}"/>'
            )
        said = _wrap(node.label, WRAP)
        mark = f"<title>{node.mark.capitalize()}</title>" if node.mark else ""
        drawn.append(f'<g class="node {node.mark}">{mark}{shape}{_text(said, x + wide / 2, y + high / 2)}</g>')
    width, height = point(far, low + 2)
    return (
        f'<svg class="dg" viewBox="0 0 {width:.0f} {height:.0f}" width="{width:.0f}" height="{height:.0f}" role="img"'
        f' aria-label="{escape(title or "Diagram")}">{"".join(drawn + labels)}</svg>'
    )


@lru_cache(maxsize=512)
def draw(text: str) -> str:
    """The picture as HTML, with every word of the diagram escaped. What can't be drawn is shown as its text."""
    if not text.strip():
        return '<p class="dg-note">No text yet.</p>'
    graph = parse(text.strip())
    if graph is None:
        note = "This can't be drawn here. Its text is below."
        return f'<p class="dg-note">{note}</p><pre class="dg-text">{escape(text)}</pre>'
    said = "; ".join(node.label for node in graph.nodes.values())
    return _svg(graph, said[:200])


STYLE = """
.dg-box { overflow: auto; max-height: 70vh; background: var(--bg); border: 1px solid var(--line); border-radius: 6px;
  padding: 6px; }
svg.dg { display: block; margin: 0 auto; font: 13px system-ui, sans-serif; }
.dg text { fill: var(--ink); text-anchor: middle; dominant-baseline: central; }
.dg text.head { fill: var(--dim); text-anchor: start; font-weight: 600; }
.dg .edge { fill: none; stroke: var(--dim); stroke-width: 1.5; }
.dg .tip { fill: var(--dim); }
.dg .label { fill: var(--bg); }
.dg .group { fill: none; stroke: var(--line); stroke-width: 1.5; stroke-dasharray: 5 4; }
.dg .node > rect, .dg .node > polygon { fill: var(--card); stroke: var(--dim); stroke-width: 1.5; }
.dg .node.new > :is(rect, polygon) { stroke: var(--green); stroke-width: 3; }
.dg .node.changed > :is(rect, polygon) { stroke: var(--needs); stroke-width: 3; stroke-dasharray: 6 3; }
.dg-note { margin: 0 0 6px; color: var(--dim); font-size: 13px; }
pre.dg-text { font: 12px ui-monospace, monospace; white-space: pre-wrap; overflow-wrap: anywhere; }
"""
