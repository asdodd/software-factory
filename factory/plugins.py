"""Finds a project's own code in plugins/, so that the kit's files stay as they are. plugins/__init__.py says how.

A file that can't be used is left out and named under Factory Issues. It never stops the factory, or a halt.
"""

import ast
import sys
from importlib import import_module, invalidate_caches
from pathlib import Path
from types import ModuleType
from typing import Any

from factory.board_tab import Extra, Tab

FOLDER = Path(__file__).resolve().parent.parent / "plugins"
OLD = "add_ons"
"""The folder's name before. A copy of the kit may still hold files there, which keep working until they are moved."""
HOLDS = {"tickets": "TICKETS", "code": "CODE", "tab": "TAB", "extra": "EXTRA", "probe": "PROBES", "model": "MODELS"}
TABLES = ("TICKETS", "CODE", "PROBES", "MODELS")
TYPES = {"tab": Tab, "extra": Extra}
CHANGEABLE = ("tab", "extra", "probe")
"""The kinds that are read again when their file changes, with no restart."""
BROKEN: dict[str, str] = {}
"""Why each file that was left out can't be used."""
READ: dict[str, int] = {}


def _forget_if_changed(path: Path) -> None:
    at = path.stat().st_mtime_ns
    if READ.get(str(path), at) != at:
        sys.modules.pop(f"{path.parent.name}.{path.stem}", None)
        invalidate_caches()
    READ[str(path)] = at


def left_behind() -> list[str]:
    """The names of the files still in the old folder."""
    return sorted(path.name for path in FOLDER.with_name(OLD).glob("*_*.py") if path.name != "__init__.py")


def modules(kind: str) -> list[ModuleType]:
    """The plug-ins of this kind that can be used. Each has what HOLDS names."""
    found = []
    name = HOLDS[kind]
    for path in (one for folder in (FOLDER.with_name(OLD), FOLDER) for one in sorted(folder.glob(f"{kind}_*.py"))):
        try:
            if kind in CHANGEABLE:
                _forget_if_changed(path)
            module = import_module(f"{path.parent.name}.{path.stem}")
            if not isinstance(getattr(module, name), dict) and name in TABLES:
                raise TypeError(f"{name} should be a dictionary")
            if kind in TYPES and not isinstance(getattr(module, name), TYPES[kind]):
                raise TypeError(f"{name} should be a {TYPES[kind].__name__}")
        except (Exception, SystemExit) as e:
            BROKEN[path.name] = f"{type(e).__name__}: {e}"
            print(f"{path.parent.name}/{path.name} can't be used: {BROKEN[path.name]}", file=sys.stderr, flush=True)
        else:
            BROKEN.pop(path.name, None)
            found.append(module)
    return found


def clashes() -> list[tuple[str, str, list[str]]]:
    """(kind, name, files) of each name that more than one plug-in brings. The last file's is the one used."""
    found = []
    for kind in ("tickets", "code", "model", "probe", "tab"):
        brought: dict[str, list[str]] = {}
        for module in modules(kind):
            part = getattr(module, HOLDS[kind])
            for name in part if isinstance(part, dict) else (part.name,):
                brought.setdefault(name, []).append(f"{module.__name__.replace('.', '/')}.py")
        found += [(kind, name, files) for name, files in brought.items() if len(files) > 1]
    return found


def past_the_api(code: str) -> list[str]:
    """The modules of factory/ that this code imports, other than factory.api."""
    found = []
    for node in ast.walk(ast.parse(code)):
        if isinstance(node, ast.Import):
            found += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module == "factory":
            found += [f"factory.{alias.name}" for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and not node.level:
            found.append(node.module or "")
    return sorted({name for name in found if name.split(".")[0] == "factory" and name != "factory.api"})


def merged(kind: str, own: dict[str, Any]) -> dict[str, Any]:
    """The kit's own, with what the plug-ins bring. A plug-in's takes the place of the kit's with the same name."""
    name = HOLDS[kind]
    return {**own, **{key: value for module in modules(kind) for key, value in getattr(module, name).items()}}
