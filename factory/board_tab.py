"""One page of the board's sidebar. Each lives in a file of its own, and `board_tabs` lists them."""

from collections.abc import Callable
from dataclasses import dataclass, field
from html import escape
from pathlib import Path


def choice(label: str, key: str, options: str, more: str = "", kind: str = "field") -> str:
    return (
        f'<span class="{kind}"><select aria-label="{label}" data-hot="{key}" aria-keyshortcuts="{key}"{more}>'
        f"{options}</select><kbd>{key}</kbd></span>"
    )


@dataclass(frozen=True)
class Source:
    """Where a page finds what it shows."""

    config: str
    state: Path
    control: Path
    tickets: Path


@dataclass(frozen=True)
class Extra:
    """Something added to the board's own pages. Its script runs after theirs."""

    style: str = ""
    script: str = ""
    dialogs: str = ""
    keys: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Tab:
    """`view` gives the page's HTML each time it is asked for. The filter hides the `data-row` parts that don't match,
    and a `data-match` drop-down in `bar` those whose attribute of that name differs."""

    name: str
    title: str
    icon: str
    view: Callable[[Source, float], str]
    bar: str = ""
    style: str = ""
    script: str = ""
    dialogs: str = ""
    keys: dict[str, str] = field(default_factory=dict)

    def html(self) -> str:
        return (
            f'<div id="{self.name}" class="finished tab" data-tab hidden><div class="bar"><h2>{escape(self.title)}</h2>'
            f'<p class="count"></p><p role="status"></p>{self.bar}</div><div class="found"></div></div>'
        )
