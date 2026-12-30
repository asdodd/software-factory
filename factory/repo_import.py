"""All repos of one group, organization or project, or of one repo with submodules, added to factory.toml in one go.

A person picks which of them the factory works in, and which are branch only, such as a subcontractor's.
"""

import argparse
import json
import re
import sys
import tomllib
from collections.abc import Mapping
from pathlib import Path
from urllib.parse import urlsplit

from factory import knobs, services, team
from factory.config import applied, control_folder, with_standards
from factory.remote import NotFound
from factory.setup import NAME, PATH, Refused
from factory.tracker import ServiceError

USE, BRANCH, SKIP = "use", "branch", "skip"
NUMBERED = re.compile(r"[A-Za-z][\w-]*")


def _numbered(cfg: dict) -> bool:
    """Whether each repo holds its own tickets, which are then named after it."""
    tickets, code = cfg.get("tickets", {}), cfg.get("code", {})
    return tickets.get("kind", code.get("kind")) == code.get("kind") and not tickets.get("issues")


def place(where: str, home: str) -> str:
    """The path in a link or a path. A link to another site is refused, since that isn't where the code is."""
    where = where.strip()
    if "://" in where:
        parts = urlsplit(where)
        if home and (parts.hostname or "") != home:
            raise SystemExit(f"That is on {parts.hostname}, but [code] in your settings is on {home}")
        where = parts.path.split("/-/")[0]
        where = re.sub(r"^/(groups|orgs|projects|users)/", "/", where)
        where = re.sub(r"^/([^/]+)/repos/([^/]+).*", r"/\1/\2", where)
    path = where.strip("/").removesuffix(".git")
    if not re.fullmatch(r"(?!\.+(/|$))[\w.~][\w.~-]*(/(?!\.+(/|$))[\w.~-]+)*", path):
        raise SystemExit("Give a group, an organization or a repo, such as web/apps, or its link")
    return path


def _home(cfg: dict) -> str:
    code = cfg.get("code", {})
    url = code.get("url", services.SITES.get(code.get("kind", ""), ""))
    return (urlsplit(url).hostname or "").removeprefix("api.")


def _name(path: str, taken: set[str], numbered: bool) -> str:
    """Short, but no two the same: web/api, and mobile-api beside it."""
    parts = path.split("/")
    for size in range(1, len(parts) + 1):
        name = re.sub(r"[^\w-]" if numbered else r"[^\w.-]", "-", "-".join(parts[-size:]))
        if numbered and not NUMBERED.fullmatch(name):
            name = f"r-{name}"
        if name.lower() not in taken:
            return name
    return next(f"{name}-{n}" for n in range(2, len(taken) + 3) if f"{name}-{n}".lower() not in taken)


def _is(cfg: dict, name: str) -> str:
    if name not in cfg.get("scope", {}).get("repos", []):
        return SKIP
    return BRANCH if name in services.branch_only(cfg) else USE


def _group(cfg: dict, name: str, path: str) -> str:
    """The entry of branch_only that covers this repo as part of a group, or ""."""
    listed = [one for one in services.branch_only_set(cfg) if one != name]
    return next((one for one in listed if services.stands_for(one, {name: path})), "")


def found(cfg: dict, where: str) -> list[dict]:
    """Each repo there: its path, the name it has or would get, whether it is known, and what is suggested for it."""
    path = place(where, _home(cfg))
    try:
        listed = services.repos_in(cfg, path)
    except NotFound as e:
        raise SystemExit(f"There is no {path}, or your token can't see it") from e
    except ServiceError as e:
        raise SystemExit(str(e)) from e
    known = {at.lower(): name for name, at in services.projects(cfg).items()}
    taken = {name.lower() for name in (*known.values(), *cfg.get("scope", {}).get("repos", []))}
    rows = []
    for at, archived in sorted(dict(listed).items(), key=lambda one: one[0].lower()):
        name = known.get(at.lower())
        new = name is None
        if name is None:
            name = _name(at, taken, _numbered(cfg))
            taken.add(name.lower())
        rows.append({
            "name": name,
            "path": at,
            "known": not new,
            "archived": archived,
            "use": (SKIP if archived else BRANCH if _group(cfg, name, at) else USE) if new else _is(cfg, name),
        })
    return rows


def add(config: str, rows: list[dict]) -> str:
    """Put these in factory.toml: `use` is use, branch or skip. Other repos stay as they are."""
    person = tomllib.loads(Path(config).read_text(encoding="utf-8"))
    cfg = applied(person)
    teamed = team.source(person) is not None
    known, scope = services.projects(cfg), (with_standards(cfg) if teamed else cfg).get("scope", {})
    used = {str(row["name"]): (str(row["path"]), row["use"]) for row in rows}
    if len(used) < len(rows):
        raise Refused("two repos have the same name")
    for name, (path, use) in used.items():
        if not NAME.fullmatch(name) or not PATH.fullmatch(path) or use not in (USE, BRANCH, SKIP):
            raise Refused(f"{name} can't be added")
        if known.get(name, path).lower() != path.lower():
            raise Refused(f"{name} is already the name of {known[name]}")
        if _numbered(cfg) and use != SKIP and not NUMBERED.fullmatch(name):
            raise Refused(f"tickets are named after repos, so {name} should have letters, digits, _ and - only")
        if use == USE and (group := _group(cfg, name, path)):
            raise Refused(
                f"{name} is in {group}, which is branch only. Take {group} out of Branch Only in Settings first"
            )
    left = {name for name, (_, use) in used.items() if use == SKIP}
    wanted = [name for name in used if name not in left]

    def listed(now: list[str], more: list[str], without: set[str]) -> list[str]:
        return [name for name in dict.fromkeys([*now, *more]) if name not in without]

    repos = listed(scope.get("repos", []), wanted, left)
    if not repos:
        raise Refused("the factory needs at least one repo")
    branch = [name for name in wanted if used[name][1] == BRANCH and not _group(cfg, name, used[name][0])]
    changes: dict[tuple[str, ...], object] = {
        ("code", "projects", name): used[name][0] for name in wanted if name not in known
    }
    lists = {"scope.repos": repos}
    only = listed(services.branch_only_set(cfg), branch, set(used) - set(branch))
    if only != services.branch_only_set(cfg):
        lists["code.branch_only"] = only
    if _numbered(cfg):
        lists["scope.projects"] = listed(scope.get("projects", []), wanted, left)
    now = {"code.branch_only": services.branch_only_set(cfg), **{f"scope.{key}": value for key, value in scope.items()}}
    mine = []
    for name, value in lists.items():
        if teamed and team.held(person, name) is None:
            if value == now.get(name):
                continue
            if team.held(team.settings(person, team.read(control_folder(person))), name) is not None:
                mine.append(knobs.KNOBS[name].title)
        changes[tuple(name.split("."))] = value
    knobs.write(config, changes)
    before = set(scope.get("repos", []))
    new = [name for name in repos if name not in before]
    gone = [name for name in scope.get("repos", []) if name not in repos]
    said = f"The factory now works in {_count(len(repos))}, {len(new)} of them new."
    said += f" Branch only: {', '.join(only)}." if only else ""
    said += f" Left out from now on: {', '.join(gone)}." if gone else ""
    if mine:
        said += f" Now your own, so your team's changes no longer reach: {', '.join(mine)}. Use Team's goes back."
    return said


def _count(number: int) -> str:
    return "1 repo" if number == 1 else f"{number} repos"


def command(config: str, asked: str) -> str:
    """`asked` is JSON: {"repos": [{"name", "path", "use"}]}."""
    try:
        return add(config, json.loads(asked)["repos"])
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise SystemExit("those repos can't be read") from e
    except Refused as e:
        raise SystemExit(str(e)) from e


def _picked(said: str, rows: list[dict]) -> set[str]:
    """The names a person typed, or their numbers in the list."""
    names: Mapping[str, str] = {
        **{str(n): row["name"] for n, row in enumerate(rows, 1)},
        **{row["path"]: row["name"] for row in rows},
        **{row["name"]: row["name"] for row in rows},
    }
    typed = said.replace(",", " ").split()
    if unknown := [one for one in typed if one not in names]:
        raise SystemExit(f"{', '.join(unknown)} isn't in the list")
    return {names[one] for one in typed}


def main(argv: list[str], config: str) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m factory import", description=__doc__)
    parser.add_argument("where", help="a group, an organization, or a repo with submodules: its path or its link")
    parser.add_argument("--branch-only", help="names, separated by commas; none for none")
    parser.add_argument("--skip", help="names to leave out, separated by commas; none for none")
    args = parser.parse_args(argv)
    rows = found(applied(tomllib.loads(Path(config).read_text(encoding="utf-8"))), args.where)
    if not rows:
        raise SystemExit("There are no repos there")
    words = {USE: "", BRANCH: "branch only", SKIP: "left out"}
    for n, row in enumerate(rows, 1):
        more = ", ".join(w for w in ("archived" if row["archived"] else "", words[row["use"]]) if w)
        print(f"{n:>4}  {row['name']}  ({row['path']}){f'  {more}' if more else ''}")

    def ask(given: str | None, use: str, what: str) -> set[str]:
        now = ", ".join(row["name"] for row in rows if row["use"] == use)
        if given is None:
            if not sys.stdin.isatty():
                return _picked(now, rows)
            given = input(f"{what}, by name or number{f' [{now}], none for none' if now else ''}: ").strip() or now
        return set() if given.strip() == "none" else _picked(given, rows)

    skip = ask(args.skip, SKIP, "Leave out")
    branch = ask(args.branch_only, BRANCH, "Branch only, such as a subcontractor's")
    for row in rows:
        row["use"] = SKIP if row["name"] in skip else BRANCH if row["name"] in branch else USE
    try:
        print(add(config, rows))
    except Refused as e:
        raise SystemExit(str(e)) from e
    return 0
