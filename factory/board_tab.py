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
LEARNING = "Learning"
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


OWN_PAGES = (
    (
        "",
        0,
        "board",
        "Dashboard",
        (
            '<rect x="3" y="3" width="7" height="10" rx="1"/><rect x="14" y="3" width="7" height="6" rx="1"/>'
            '<rect x="3" y="17" width="7" height="4" rx="1"/><rect x="14" y="13" width="7" height="8" rx="1"/>'
        ),
    ),
    (
        TICKETS,
        1,
        "ready",
        "Up Next",
        '<path d="M4 6h16M4 12h9M4 18h9"/><path d="M17 12v7M13.8 16l3.2 3.2 3.2-3.2"/>',
    ),
    (
        TICKETS,
        2,
        "done",
        "Completed Tickets",
        '<circle cx="12" cy="12" r="9"/><path d="M8 12.5l2.7 2.7L16 9.5"/>',
    ),
    (
        TICKETS,
        40,
        "recurring",
        "Recurring Tasks",
        '<path d="M20 11a8 8 0 0 0-14.5-4M4 13a8 8 0 0 0 14.5 4"/><path d="M5 3v4h4M19 21v-4h-4"/>',
    ),
    (
        FOOT,
        95,
        "models",
        "Model Usage",
        '<path d="M4 18a8.5 8.5 0 1 1 16 0"/><path d="M12 15l4-5"/><circle cx="12" cy="15.5" r="1"/>',
    ),
    (
        FOOT,
        99,
        "issues",
        "Factory Issues",
        '<path d="M12 4L2.8 20h18.4z"/><path d="M12 10v4.5M12 17.3v.1"/>',
    ),
)
"""The board's own pages in the sidebar: group, place, name, title and icon."""

Things = dict[str, dict[str, str | Rising]]
"""What a page lists that can be unread: `{row: {part: version}}`, as factory.unread tells."""


class Task(NamedTuple):
    """What a step of the tour asks you to do: done once `at` got `times` events of the kind `on`. `practice`
    changes something, so it is asked only on the practice board.
    """

    say: str
    at: str
    on: str = "click"
    times: int = 1
    practice: bool = False


class Step(NamedTuple):
    """A step of the tour on `page`, a sidebar page's name. A page's own file declares its steps.

    `at` is what it outlines, by default the page's sidebar entry and heading. A tuple is choices, the first that can
    be used. The step is offered when `needs` is on the page, and `order` places it among its page's steps. `opens`
    is clicked first, the first of them that is there, unless `unless` is; `dialog` is the window that then holds
    the step. `first` outlines only the first match, `real` leaves the step out on the practice board, `demo` shows
    the sidebar opening and closing, and `group` is for a step that is under no page's drop-down.
    """

    page: str
    name: str
    more: str = ""
    at: str | tuple[str, ...] = ""
    needs: str = ""
    order: int = 50
    group: str = ""
    task: Task | None = None
    opens: tuple[str, ...] = ()
    unless: str = ""
    dialog: str = ""
    first: bool = False
    real: bool = False
    demo: bool = False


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
    is on, when `area` doesn't say. `tour` is its steps in the tour, and `deeper` those of its drop-down's deeper
    tour.
    """

    area: str
    page: str = ""
    views: dict[str, Callable[[Source, float], str]] = field(default_factory=dict)
    style: str = ""
    script: str = ""
    dialogs: str = ""
    keys: Keys = field(default_factory=dict)
    tour: tuple[Step, ...] = ()
    deeper: tuple[Step, ...] = ()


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

    `tour` and `deeper` are as an Extra's.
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
    tour: tuple[Step, ...] = ()
    deeper: tuple[Step, ...] = ()

    def html(self) -> str:
        return (
            f'<div id="{self.name}" class="finished tab" data-tab hidden><div class="bar"><h2>{escape(self.title)}</h2>'
            f'<p class="count"></p><p role="status"></p>{self.bar}{READ_BUTTONS if self.things else ""}</div>'
            + (self.body or '<div class="found"></div>')
            + "</div>"
        )
