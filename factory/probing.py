"""What a check of an environment is given and gives back.

To add a kind of check, write a function that takes a Check and returns Results, and list it in the `PROBES` of a
`factory/probe_*.py` file, or of one in add_ons/ if only one project needs it. It only reads, and it raises Unknown
when it can't tell, or Missing when what was asked for isn't there. `declare` its settings, so that Settings can add
it.
"""

from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from importlib import import_module
from pathlib import Path
from typing import Any

from factory import add_ons

OK, WARN, BAD, UNKNOWN = "ok", "warn", "bad", "unknown"
SECONDS = 30
TEXT, NUMBER, NAMES, PAIRS = "text", "number", "names", "pairs"


class Unknown(Exception):
    """A check couldn't find out, which says nothing about the environment itself."""


class KeysRefused(Unknown):
    """The keys pasted for the environment weren't accepted."""


class Missing(Unknown):
    """It could be asked, and what a check's settings name isn't there."""


@dataclass(frozen=True)
class Result:
    """How one thing is. `metrics` holds its numbers by name, unit included, such as {"CPU %": 41.5}."""

    name: str
    status: str
    detail: str = ""
    link: str = ""
    metrics: dict[str, float] = field(default_factory=dict)
    missing: bool = False
    refused: bool = False
    keyed: bool = False
    """Whether its check was given pasted keys, so that how it went says whether they are accepted."""


@dataclass(frozen=True)
class Check:
    """One [[environments.list.checks]], with its environment's defaults filled in."""

    environment: str
    kind: str
    name: str
    settings: Mapping[str, Any]
    keys: Mapping[str, str] = field(default_factory=dict, repr=False)

    def need(self, name: str) -> Any:
        if name not in self.settings:
            raise Missing(f"its settings have no {name}")
        return self.settings[name]

    def listed(self, name: str) -> list[str]:
        value = self.settings.get(name, [])
        return [value] if isinstance(value, str) else list(value)


Probe = Callable[[Check], list[Result]]


@dataclass(frozen=True)
class Field:
    """One setting of a kind of check. A `shared` one is usually given once for a whole environment."""

    name: str
    title: str
    kind: str = TEXT
    needed: bool = False
    shared: bool = False
    hint: str = ""


def declare(*fields: Field) -> Callable[[Probe], Probe]:
    """Say which settings a probe reads, so that the board can ask for them. A probe that says nothing, such as one
    that runs a program of the person's own, can only be written into factory.toml by hand."""

    def mark(probe: Probe) -> Probe:
        probe.__dict__["fields"] = fields
        return probe

    return mark


def fields_of(probe: Probe) -> tuple[Field, ...] | None:
    return getattr(probe, "fields", None)


def judge(value: float, settings: Mapping[str, Any]) -> str:
    """Compare a number with bad_above, bad_below, warn_above and warn_below."""
    for status in (BAD, WARN):
        above, below = settings.get(f"{status}_above"), settings.get(f"{status}_below")
        if (above is not None and value > above) or (below is not None and value < below):
            return status
    return OK


def _found() -> Iterator[tuple[str, Probe]]:
    for path in sorted(Path(__file__).parent.glob("probe_*.py")):
        yield from import_module(f"factory.{path.stem}").PROBES.items()
    for module in add_ons.modules("probe"):
        yield from module.PROBES.items()


def probes() -> dict[str, Probe]:
    return dict(_found())
