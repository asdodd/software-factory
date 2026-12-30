"""Look up what factory.toml leaves out, and keep the answers for factory/found.py.

A lookup happens once a day, and after the file changes. It asks no model, and only for what is missing.
"""

import json
import os
import tomllib
from collections.abc import Callable, Mapping
from dataclasses import asdict
from pathlib import Path
from typing import Any

from factory import services, setup
from factory.config import applied as with_team
from factory.config import load_config, with_standards
from factory.found import Found, applied, kept_file, read, tool_of
from factory.remote import NotFound
from factory.store import found_path, write_atomic
from factory.tracker import ServiceError

EVERY_SECONDS = 86400
RETRY_SECONDS = 3600


def suggested_agents(cores: int, memory: int) -> int:
    """Half the cores or a quarter of the GB of memory, whichever is less."""
    return max(1, min(cores // 2, round(memory / 2**30) // 4))


def _memory() -> int:
    return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")


Lookup = tuple[str, str, str, Callable[[], Any]]
"""(setting, where it comes from, the tool, how to ask: a falsy answer is nothing found)"""


def _lookups(raw: dict) -> list[Lookup]:
    """What to ask about: only what the file leaves out, or a list it could add to."""
    cfg = with_standards(raw)
    code, tickets, scope = (cfg.get(name, {}) for name in ("code", "tickets", "scope"))
    wanted: list[Lookup] = []

    def want(name: str, source: str, ask: Callable[[], Any], tool: str = "") -> None:
        wanted.append((name, source, tool, ask))

    kind = code.get("kind") or setup._guess_code()
    if not code.get("kind"):
        want("code.kind", "the remotes of your clones", lambda: kind)
    if kind and kind not in setup.APIS and not code.get("url"):
        want("code.url", "the remotes of your clones", lambda: setup._guess_url(kind))
    if kind and kind not in services.TICKETS and not tickets.get("kind"):
        want("tickets.kind", f"{services.CODE[kind].name}, which holds no tickets", lambda: "jira")

    listed = services.projects(cfg)

    def clones() -> dict[str, str]:
        return {
            name: path
            for name, (host, path) in setup._remotes().items()
            if setup._tool_of(host) in (kind, "")
            and name not in listed
            and path not in listed.values()
            and setup.NAME.fullmatch(name)
            and setup.PATH.fullmatch(path)
        }

    want("code.projects", "the clones in repos/", clones)
    if "max_agents" not in raw.get("supervisor", {}):
        want(
            "supervisor.max_agents",
            "this computer's cores and memory, which others on it share",
            lambda: suggested_agents(os.cpu_count() or 1, _memory()),
        )

    held = {**cfg, "code": {**code, "projects": listed}}
    mine = tickets.get("kind") or (code.get("kind") if code.get("kind") in services.TICKETS else None)
    if mine in services.TICKETS:
        name, tool = services.TICKETS[mine].name, tool_of(cfg, "tickets")
        if not scope.get("user"):
            want("scope.user", f"your {name} account", lambda: services.tickets(held).whoami(), tool)
        if mine == "jira" and not scope.get("projects"):
            want(
                "scope.projects",
                "the open tickets assigned to you",
                lambda: services.tickets(held).my_projects(),
                tool,
            )
    if code.get("kind") in services.CODE and listed:
        host, tool = services.CODE[code["kind"]].name, tool_of(cfg, "code")
        user = scope.get("user")
        if user and "people" not in scope and tool != tool_of(cfg, "tickets"):

            def people() -> list[str]:
                name = services.code(held).whoami()
                return [name] if name and name != user else []

            want("scope.people", f"your {host} account", people, tool)

        def closed() -> list[str]:
            adapter, already = services.code(held), services.branch_only(cfg)
            return [name for name in listed if name not in already and adapter.may_open_mrs(name) is False]

        want("code.branch_only", f"{host}, which lets you open no MRs there", closed, tool)
    return wanted


def look(raw: dict, before: Mapping[str, Found], now: float) -> dict[str, Found]:
    """`raw` is factory.toml as written. One that can't be asked keeps its last value."""
    found: dict[str, Found] = {}
    for name, source, tool, ask in _lookups(raw):
        try:
            value = ask()
        except (Exception, SystemExit) as e:
            why = e.short if isinstance(e, (ServiceError, NotFound)) else "it couldn't be read"
            old = before.get(name)
            if old and old.tool == tool:
                found[name] = Found(old.value, old.source, old.at, tool, why)
            else:
                found[name] = Found(None, source, now, tool, why)
            continue
        if value:
            found[name] = Found(value, source, now, tool)
    return found


def due(state_dir: str | Path, changed: int, now: float) -> bool:
    kept = kept_file(state_dir)
    if kept.get("config") != changed:
        return True
    age = now - kept.get("looked", 0)
    failed = any(one.failed for one in read(state_dir).values())
    return age >= EVERY_SECONDS or (failed and age >= RETRY_SECONDS)


def tend(config: str, now: float) -> bool:
    """Look when it is due. Whether what is used without asking changed."""
    raw = with_team(tomllib.loads(Path(config).read_text(encoding="utf-8")))
    cfg = with_standards(raw)
    if services.is_file(cfg):
        return False
    state_dir = load_config(config)["supervisor"]["state_dir"]
    changed = Path(config).stat().st_mtime_ns
    if not due(state_dir, changed, now):
        return False
    services.adopt_tokens(cfg, setup.env_file())
    before = read(state_dir)
    found = look(raw, before, now)
    kept = {
        **kept_file(state_dir),
        "config": changed,
        "looked": now,
        "found": {n: asdict(f) for n, f in found.items()},
    }
    write_atomic(found_path(state_dir), json.dumps(kept))
    return applied(raw, before) != applied(raw, found)
