"""What is not set up right: the settings, the tokens, and the connections to the ticket and code tools.

    python3 -B -m factory.check --config factory.toml

It only reads. The board runs it when it starts and every few minutes, and lists what it finds.
"""

import argparse
import shutil
import sys
import tomllib
from collections.abc import Iterator
from pathlib import Path

from factory import services
from factory.agent import DEFAULT_AGENT
from factory.config import load_config
from factory.remote import Issue
from factory.tracker import Scope, ServiceError
from factory.version import KIT, edited, pinned

EXAMPLE = Path(__file__).parent / "factory.example.toml"
AGENTS = "Agents"


def issue(text: str, fix: str, *stops: str) -> Issue:
    return Issue(text=text, fix=fix, stops=list(dict.fromkeys(stops)))


def _placeholders(name: str, value: object) -> Iterator[str]:
    if isinstance(value, dict):
        for key, inner in value.items():
            yield from [name] if key.startswith("<") else _placeholders(f"{name}.{key}", inner)
    elif isinstance(value, list):
        for inner in value:
            yield from _placeholders(name, inner)
    elif isinstance(value, str) and value.startswith("<") and value.endswith(">"):
        yield name


def _settings(cfg: dict) -> Iterator[Issue]:
    names = services.names(cfg)
    parts = {**cfg, "agent.models": cfg.get("agent", {}).get("models", {})}
    unfilled = {part: list(dict.fromkeys(_placeholders(part, parts.get(part, {}))))
                for part in ("scope", "tickets", "code", "limits", "agent.models")}
    if any(unfilled.values()):
        stops = {"tickets": names[0], "code": names[-1], "agent.models": AGENTS}
        yield issue("Some settings still hold a placeholder",
                    f"Fill in {', '.join(name for held in unfilled.values() for name in held)}.",
                    *(stops[part] for part, held in unfilled.items() if held and part in stops))
    problem = Scope.from_config(cfg["scope"]).problem() if "scope" in cfg else "there is no [scope]"
    if problem:
        yield issue("The factory doesn't know which tickets are yours", f"In [scope]: {problem}.")
    start = cfg.get("launcher", {}).get("start")
    if not start:
        yield issue("Agents can't start", "Set start and stop in [launcher].", AGENTS)
    elif not shutil.which(start[0]):
        yield issue("Agents can't start on this machine", f"[launcher] uses {start[0]}, which isn't installed here.",
                    AGENTS)
    program = {**DEFAULT_AGENT, **cfg.get("agent", {})}["first"][0]
    if not shutil.which(program):
        yield issue("Agents have no program to run", f"[agent] uses {program}, which isn't installed here.", AGENTS)


def _connections(cfg: dict) -> Iterator[Issue]:
    names = services.names(cfg)
    if services.is_file(cfg):
        try:
            services.make_tracker(cfg).ready(Scope.from_config(cfg.get("scope")))
        except ServiceError as e:
            yield issue(e.short, "", e.service)
        except (KeyError, OSError):
            yield issue("Tickets can't be read", "[tickets] path should name the tickets file.", *names)
        return
    try:
        yield from services.tickets(cfg).problems(cfg.get("scope", {}).get("projects", []))
    except SystemExit as e:
        yield issue("Tickets can't be read", f"{e}.", names[0])
    try:
        yield from services.code(cfg).problems()
    except SystemExit as e:
        yield issue("Code can't be read", f"{e}.", names[-1])


def own_copy(kit: Path = KIT) -> Iterator[Issue]:
    """Nothing should change the copy that the factory runs from, except factory.install."""
    if pinned(kit) and edited(kit):
        yield issue("The factory's own copy was edited",
                    f"In {kit}, look at git status and undo it. Changes to the kit go through an MR.")


def used(path: str | Path) -> list[str]:
    """What the factory has to be connected to."""
    try:
        return [*services.names(load_config(path)), AGENTS]
    except (OSError, ValueError, AttributeError, TypeError):
        return [*services.names({}), AGENTS]


def find(path: str | Path) -> list[Issue]:
    """Every problem, each with its fix. An empty list means the setup works."""
    names = used(path)
    if Path(path).resolve() == EXAMPLE.resolve():
        return [issue("This is the example setup, so no real tickets show",
                      "Copy factory/factory.example.toml to factory.toml, fill it in, and start the board again.",
                      *names)]
    try:
        cfg = load_config(path)
    except (OSError, tomllib.TOMLDecodeError) as e:
        return [issue("The settings can't be read", f"{path}: {e}", *names)]
    found = list(own_copy())
    for part in (_settings, _connections):
        try:
            found.extend(part(cfg))
        except (AttributeError, TypeError):
            found.append(issue("The settings have the wrong shape", "Compare them with factory.example.toml and "
                               "factory.trackers.example.toml.", *names))
    return list({one["text"]: one for one in found}.values())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check the settings and the connections.")
    parser.add_argument("--config", default="factory.toml")
    found = find(parser.parse_args(argv).config)
    for one in found:
        print(f"{one['text']}. {one['fix']}")
    print(f"{len(found)} issue(s)" if found else "Everything is set up.")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
