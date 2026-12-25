"""What a check of an environment is given and gives back.

To add a kind of check, write a function that takes a Check and returns Results, and list it in the `PROBES` of a
`factory/probe_*.py` file. It only reads, and it raises Unknown when it can't tell.
"""

from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from importlib import import_module
from pathlib import Path
from typing import Any

OK, WARN, BAD, UNKNOWN = "ok", "warn", "bad", "unknown"
SECONDS = 30


class Unknown(Exception):
    """A check couldn't find out, which says nothing about the environment itself."""


@dataclass(frozen=True)
class Result:
    """How one thing is. `metrics` holds its numbers by name, unit included, such as {"CPU %": 41.5}."""

    name: str
    status: str
    detail: str = ""
    link: str = ""
    metrics: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class Check:
    """One [[environments.list.checks]], with its environment's defaults filled in."""

    environment: str
    kind: str
    name: str
    settings: Mapping[str, Any]

    def need(self, name: str) -> Any:
        if name not in self.settings:
            raise Unknown(f"its settings have no {name}")
        return self.settings[name]

    def listed(self, name: str) -> list[str]:
        value = self.settings.get(name, [])
        return [value] if isinstance(value, str) else list(value)


Probe = Callable[[Check], list[Result]]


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


def probes() -> dict[str, Probe]:
    return dict(_found())
