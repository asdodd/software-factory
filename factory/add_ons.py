"""Finds a project's own code in add_ons/, so that the kit's files stay as they are. add_ons/__init__.py says how.

A file that can't be used is left out and named under Factory Issues. It never stops the factory, or a halt.
"""

import sys
from importlib import import_module
from pathlib import Path
from types import ModuleType
from typing import Any

FOLDER = Path(__file__).resolve().parent.parent / "add_ons"
HOLDS = {"tickets": "TICKETS", "code": "CODE", "tab": "TAB", "extra": "EXTRA", "probe": "PROBES"}
TABLES = ("TICKETS", "CODE", "PROBES")
BROKEN: dict[str, str] = {}
"""Why each file that was left out can't be used."""


def modules(kind: str) -> list[ModuleType]:
    """The add-ons of this kind that can be used. Each has what HOLDS names."""
    found = []
    name = HOLDS[kind]
    for path in sorted(FOLDER.glob(f"{kind}_*.py")):
        try:
            module = import_module(f"{FOLDER.name}.{path.stem}")
            if not isinstance(getattr(module, name), dict) and name in TABLES:
                raise TypeError(f"{name} should be a dictionary")
        except (Exception, SystemExit) as e:
            BROKEN[path.name] = f"{type(e).__name__}: {e}"
            print(f"add_ons/{path.name} can't be used: {BROKEN[path.name]}", file=sys.stderr, flush=True)
        else:
            BROKEN.pop(path.name, None)
            found.append(module)
    return found


def merged(kind: str, own: dict[str, Any]) -> dict[str, Any]:
    """The kit's own, with what the add-ons bring. An add-on's takes the place of the kit's with the same name."""
    name = HOLDS[kind]
    return {**own, **{key: value for module in modules(kind) for key, value in getattr(module, name).items()}}
