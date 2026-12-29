"""One page of the board's sidebar, or an addition to its own pages. Each is a file, which `board_tabs` finds."""

from collections.abc import Callable
from dataclasses import dataclass, field
from html import escape
from pathlib import Path
from typing import NamedTuple


def choice(label: str, key: str, options: str, more: str = "", kind: str = "field") -> str:
    return (
        f'<span class="{kind}"><select aria-label="{label}" data-hot="{key}" aria-keyshortcuts="{key}"{more}>'
        f"{options}</select><kbd>{key}</kbd></span>"
    )


READ_BUTTONS = (
    '<button type="button" data-read data-hot="Shift+V">Mark Read</button>'
    '<button type="button" data-read-all data-hot="Shift+E">Mark All Read</button>'
)


TICKETS, PLANNING, FOOT = "Tickets", "Planning", "Settings & Help"
MONITORING, REPORTS = "Monitoring", "Factory Reports"
"""The sidebar's drop-downs, the last one at its bottom. A page whose group is "" has a place of its own."""

DASHBOARD, UP_NEXT, FULL_CONTEXT = "Dashboard", "Up Next", "Full Context of a Ticket"
OTHER_PAGES, WHOLE_BOARD = "Other Pages", "The Whole Board"
AREAS = (DASHBOARD, UP_NEXT, FULL_CONTEXT, OTHER_PAGES, WHOLE_BOARD)
"""Where an addition shows. Pick Features lists them by it."""

EVERYWHERE, IN_A_TICKET = "", "context"
Keys = dict[str, dict[str, str]]
"""What hot keys do, by the pages they work on: one or more names, EVERYWHERE, or IN_A_TICKET for its full context."""


class Rising(NamedTuple):
    """A version that is news only once it has risen by more than `step` since it was read."""

    value: float
    step: float = 0


Things = dict[str, dict[str, str | Rising]]
"""What a page lists that can be unread: `{row: {part: version}}`, as factory.unread tells."""


@dataclass(frozen=True)
class Source:
    """Where a page finds what it shows. `key` is the ticket, when `<view>/<KEY>` was asked for."""

    config: str
    state: Path
    control: Path
    tickets: Path
    key: str = ""


@dataclass(frozen=True)
class Extra:
    """Something added to the board's own pages, in one of `AREAS`.

    Its script runs after theirs, in a scope of its own, and can `look` at its `views`. `page` names the page it
    is on, when `area` doesn't say.
    """

    area: str
    page: str = ""
    views: dict[str, Callable[[Source, float], str]] = field(default_factory=dict)
    style: str = ""
    script: str = ""
    dialogs: str = ""
    keys: Keys = field(default_factory=dict)


@dataclass(frozen=True)
class Tab:
    """`group` is where the page is in the sidebar, and `place` orders those of a group. `view` gives the page's HTML
    each time it is asked for.

    It is shown in the `.found` part, which `body` has to hold when it says more than that. `views` are what its
    script can `look` at besides.

    `things` gives what can be unread on it, or None while it can't tell. Each row's element has
    `data-thing="<row>"`. The page then has a number in the sidebar.

    The filter hides the `data-row` parts that don't match, and a `data-match` drop-down in `bar` those whose
    attribute of that name differs.
    """

    name: str
    title: str
    icon: str
    view: Callable[[Source, float], str]
    group: str = ""
    place: int = 0
    bar: str = ""
    style: str = ""
    script: str = ""
    dialogs: str = ""
    keys: Keys = field(default_factory=dict)
    views: dict[str, Callable[[Source, float], str]] = field(default_factory=dict)
    body: str = ""
    things: Callable[[Source, float], Things | None] | None = None

    def html(self) -> str:
        return (
            f'<div id="{self.name}" class="finished tab" data-tab hidden><div class="bar"><h2>{escape(self.title)}</h2>'
            f'<p class="count"></p><p role="status"></p>{self.bar}{READ_BUTTONS if self.things else ""}</div>'
            + (self.body or '<div class="found"></div>')
            + "</div>"
        )
