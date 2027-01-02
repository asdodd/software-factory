"""The board's extra pages and what is added to its own, found by file name.

`factory/tab_*.py` has a `TAB`, and `factory/extra_*.py` an `EXTRA`. To drop one, delete its file. A project's own are
in plugins/.
"""

from collections.abc import Callable, Iterator, Set
from dataclasses import dataclass, replace
from html import escape
from importlib import import_module
from pathlib import Path
from types import ModuleType
from typing import TypeVar

from factory import plugins
from factory.board_tab import Extra, Source, Tab

Part = TypeVar("Part", Tab, Extra)


def _kits(kind: str) -> Iterator[ModuleType]:
    for path in sorted(Path(__file__).parent.glob(f"{kind}_*.py")):
        yield import_module(f"factory.{path.stem}")


def kit_tabs() -> tuple[Tab, ...]:
    return tuple(module.TAB for module in _kits("tab"))


@dataclass(frozen=True)
class Feature:
    """`file` is its module's name, and `about` what that says of itself."""

    file: str
    about: str
    part: Tab | Extra


def _feature(module: ModuleType, part: Tab | Extra) -> Feature:
    """A plug-in's file keeps its folder, so that it is turned off apart from a file of the kit with the same name."""
    about = (module.__doc__ or "").strip().partition("\n")[0]
    if id(part) in REPLACED:
        about = f"{about} In place of the kit's page, which turning this off brings back.".strip()
    return Feature(module.__name__.removeprefix("factory."), about, part)


View = Callable[[Source, float], str]


def _safe(view: View, what: str, otherwise: View | None = None) -> View:
    """A project's own view that fails says why, above what the kit's gives."""

    def safe(source: Source, now: float) -> str:
        try:
            return view(source, now)
        except (Exception, SystemExit) as e:
            said = f'<p class="problem">The plug-in for this {what} failed: {escape(f"{type(e).__name__}: {e}")}</p>'
            return said + (otherwise(source, now) if otherwise else "")

    return safe


def _guarded(tab: Tab, kits: Tab | None) -> Tab:
    views = {name: _safe(view, "page", kits.views.get(name) if kits else None) for name, view in tab.views.items()}
    return replace(tab, view=_safe(tab.view, "page", kits.view if kits else None), views=views)


def _guarded_extra(extra: Extra) -> Extra:
    return replace(extra, views={name: _safe(view, "addition") for name, view in extra.views.items()})


def refresh() -> None:
    """Find the pages again, so that a plug-in that was just written shows. One with the name of a page of the kit
    takes its place."""
    global TABS, EXTRAS, FEATURES, PLUGGED, REPLACED
    tabs = {module.TAB.name: (module, module.TAB) for module in _kits("tab")}
    kits = {name: tab for name, (_, tab) in tabs.items()}
    replaced, plugged = {}, set()
    for module in plugins.modules("tab"):
        name = module.TAB.name
        tab = _guarded(module.TAB, kits.get(name))
        tabs[name] = (module, tab)
        plugged.add(id(tab))
        if name in kits:
            replaced[id(tab)] = kits[name]
    added = [(module, _guarded_extra(module.EXTRA)) for module in plugins.modules("extra")]
    plugged.update(id(extra) for _, extra in added)
    PLUGGED, REPLACED = frozenset(plugged), replaced
    extras = [*((module, module.EXTRA) for module in _kits("extra")), *added]
    TABS = tuple(sorted((tab for _, tab in tabs.values()), key=lambda tab: tab.place))
    EXTRAS = tuple(extra for _, extra in extras)
    FEATURES = tuple(_feature(module, part) for module, part in (*tabs.values(), *extras))


PLUGGED: frozenset[int] = frozenset()
REPLACED: dict[int, Tab] = {}
TABS: tuple[Tab, ...] = ()
EXTRAS: tuple[Extra, ...] = ()
FEATURES: tuple[Feature, ...] = ()
refresh()


def plugged(part: Tab | Extra) -> bool:
    return id(part) in PLUGGED


def shown(parts: tuple[Part, ...], off: Set[str]) -> tuple[Part, ...]:
    """Without what is turned off. A plug-in that is off gives its page back to the kit's."""
    hidden = {id(one.part) for one in FEATURES if one.file in off}
    found: list[Part] = []
    for part in parts:
        if id(part) not in hidden:
            found.append(part)
        elif isinstance(kits := REPLACED.get(id(part)), type(part)):
            found.append(kits)
    return tuple(found)
