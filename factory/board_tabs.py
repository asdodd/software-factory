"""The board's extra pages and what is added to its own, found by file name.

`factory/tab_*.py` has a `TAB`, and `factory/extra_*.py` an `EXTRA`. To drop one, delete its file. A project's own are
in add_ons/.
"""

from collections.abc import Iterator, Set
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path
from types import ModuleType
from typing import TypeVar

from factory import add_ons
from factory.board_tab import Extra, Tab

Part = TypeVar("Part", Tab, Extra)


def _found(kind: str) -> Iterator[ModuleType]:
    for path in sorted(Path(__file__).parent.glob(f"{kind}_*.py")):
        yield import_module(f"factory.{path.stem}")
    yield from add_ons.modules(kind)


@dataclass(frozen=True)
class Feature:
    """`file` is its module's name, and `about` what that says of itself."""

    file: str
    about: str
    part: Tab | Extra


TABS: tuple[Tab, ...] = tuple(sorted((module.TAB for module in _found("tab")), key=lambda tab: tab.place))
EXTRAS: tuple[Extra, ...] = tuple(module.EXTRA for module in _found("extra"))
FEATURES: tuple[Feature, ...] = tuple(
    Feature(module.__name__.rpartition(".")[2], (module.__doc__ or "").strip().partition("\n")[0], part)
    for kind in ("tab", "extra")
    for module in _found(kind)
    for part in (getattr(module, kind.upper()),)
)


def shown(parts: tuple[Part, ...], off: Set[str]) -> tuple[Part, ...]:
    hidden = {id(one.part) for one in FEATURES if one.file in off}
    return tuple(part for part in parts if id(part) not in hidden)
