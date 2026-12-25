"""The board's extra pages and what is added to its own, found by file name.

`factory/tab_*.py` has a `TAB`, and `factory/extra_*.py` an `EXTRA`. To drop one, delete its file.
"""

from collections.abc import Iterator
from importlib import import_module
from pathlib import Path
from types import ModuleType

from factory.board_tab import Extra, Tab


def _found(kind: str) -> Iterator[ModuleType]:
    for path in sorted(Path(__file__).parent.glob(f"{kind}_*.py")):
        yield import_module(f"factory.{path.stem}")


TABS: tuple[Tab, ...] = tuple(sorted((module.TAB for module in _found("tab")), key=lambda tab: tab.place))
EXTRAS: tuple[Extra, ...] = tuple(module.EXTRA for module in _found("extra"))
