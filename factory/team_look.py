"""Read the team file, keep its last good copy, and write one from a person's settings (factory.team).

The file is a path, or a file in a git repo. The repo is only fetched from: nothing is ever pushed to it.
"""

import hashlib
import json
import os
import re
import time
import tomllib
from pathlib import Path
from typing import Any

from factory import git_access, knobs, team
from factory.config import applied, control_folder
from factory.hook import FACTORY_RUN
from factory.setup import NAME, PATH, Refused, toml
from factory.store import locked, team_clone_dir, team_path, write_atomic

PATH_SECONDS, GIT_SECONDS = 10, 300
MOST_BYTES = 100_000
TITLES = {"code.projects": "Repo Paths", "tickets.project": "Ticket Project", team.LOCKS: "Locked Settings"}


class Unreadable(Exception):
    pass


def title(name: str) -> str:
    return knobs.KNOBS[name].title if name in knobs.KNOBS else TITLES.get(name, name)


def _strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    inner = value.values() if isinstance(value, dict) else value if isinstance(value, list) else []
    return [found for one in inner for found in _strings(one)]


def _repos(data: dict) -> set[str]:
    """Every repo the file names, so that one of its settings can name a repo the person has added."""
    found: set[str] = set()
    for name in ("code.projects", "scope.repos", "code.targets", "code.branch_only"):
        value = team.held(data, name)
        if isinstance(value, (dict, list)):
            found |= {one for one in value if isinstance(one, str)}
    return found


def _value(name: str, value: Any, repos: set[str]) -> Any:
    """The setting as it is used, or None when the file leaves it empty. Raises Refused."""
    if any(one.strip().startswith("-") for one in _strings(value)):
        raise Refused(f"{title(name)} can't start with a dash")
    if name == "code.projects":
        if not isinstance(value, dict) or not all(
            isinstance(path, str) and NAME.fullmatch(repo) and PATH.fullmatch(path) for repo, path in value.items()
        ):
            raise Refused("[code.projects] should give a path, such as team/portal, for each repo")
        return value or None
    if name == "tickets.project":
        if not isinstance(value, str) or not knobs.NAME.fullmatch(value):
            raise Refused("Ticket Project should be one name")
        return value
    knob = knobs.KNOBS[name]
    if knob.kind == knobs.TARGETS and not isinstance(value, dict):
        raise Refused("[code.targets] should give branches for each repo")
    said = knobs.read(knob, value, repos)
    return None if said == {} else said


def parse(text: str) -> tuple[dict, list[str]]:
    """(the team's settings, the names in the file that are ignored). Raises Refused when the file is broken."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        raise Refused(f"it isn't valid TOML: {e}") from e
    found: dict = {}
    ignored: list[str] = []

    def walk(table: dict, before: str) -> None:
        for key, value in table.items():
            name = f"{before}{key}"
            if name in team.SHARED or name == team.LOCKS:
                continue
            if isinstance(value, dict) and value:
                walk(value, f"{name}.")
            else:
                ignored.append(name)

    walk(data, "")
    repos = _repos(data)
    for name in team.SHARED:
        value = team.held(data, name)
        if value is not None and (said := _value(name, value, repos)) is not None:
            team.put(found, name, said)
    fixed = team.held(data, team.LOCKS)
    if fixed is not None:
        if not isinstance(fixed, list) or not all(isinstance(one, str) for one in fixed):
            raise Refused("[locked] settings should be a list of names")
        ignored += [f"{team.LOCKS}: {one}" for one in fixed if one not in team.SHARED]
        team.put(found, team.LOCKS, [one for one in fixed if one in team.SHARED])
    return found, ignored


def _said(name: str, value: Any) -> str:
    if value in (None, "", [], {}):
        return "nothing"
    if name in knobs.KNOBS:
        return knobs.shown(knobs.KNOBS[name], value)
    if isinstance(value, dict):
        return ", ".join(f"{key}={one}" for key, one in value.items())
    return ", ".join(value) if isinstance(value, list) else str(value)


def differences(old: dict, new: dict) -> list[str]:
    return [
        f"{title(name)}: {_said(name, team.held(old, name))} is now {_said(name, team.held(new, name))}."
        for name in (*team.SHARED, team.LOCKS)
        if team.held(old, name) != team.held(new, name)
    ]


def _plain(said: str) -> str:
    """What git said, on one line and without a user or password in an address."""
    lines = [line.strip() for line in said.splitlines() if line.strip()]
    said = next((line for line in lines if line.startswith(("fatal:", "error:"))), lines[-1] if lines else "")
    return re.sub(r"//[^/@\s]+@", "//", said)[:300]


def _git(*args: str | Path) -> str:
    done = git_access.quiet(*args)
    if done.returncode:
        raise Unreadable(f"git can't read it. {_plain(done.stderr)}")
    return done.stdout


def _from_repo(src: dict[str, str], control: Path, kept: dict) -> tuple[str | None, str]:
    """(the file's text, or None when the repo hasn't moved, and the commit it is at)."""
    repo, branch = src["repo"], src.get("branch", "")
    if repo.startswith("-") or branch.startswith("-"):
        raise Unreadable("[team] repo and branch can't start with a dash")
    ref = f"refs/heads/{branch}" if branch else "HEAD"
    listed = _git("ls-remote", "--", repo, ref).split()
    if not listed:
        raise Unreadable(f"there is no branch {branch or 'to read'} in its repo")
    if listed[0] == kept.get("sha"):
        return None, listed[0]
    clone = team_clone_dir(control)
    if not (clone / "HEAD").exists():
        _git("init", "--quiet", "--bare", clone)
    _git("-C", clone, "fetch", "--quiet", "--depth", "1", "--no-tags", "--", repo, ref)
    at = f"FETCH_HEAD:{src['file']}"
    size = git_access.quiet("-C", clone, "cat-file", "-s", at)
    if size.returncode:
        raise Unreadable(f"the repo has no file {src['file']}")
    if int(size.stdout) > MOST_BYTES:
        raise Unreadable("it is too large")
    return _git("-C", clone, "show", at), listed[0]


def _from_path(src: dict[str, str], beside: Path) -> str:
    path = beside / Path(src["file"]).expanduser()
    try:
        if path.stat().st_size > MOST_BYTES:
            raise Unreadable("it is too large")
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise Unreadable("there is no such file") from None
    except (OSError, UnicodeDecodeError) as e:
        raise Unreadable(f"it can't be read ({type(e).__name__})") from None


def tend(config: str | Path, now: float | None = None) -> bool:
    """Take up a new version of the team file. True when what is kept changed."""
    if os.environ.get(FACTORY_RUN):
        return False
    path = Path(config).resolve()
    person = tomllib.loads(path.read_text(encoding="utf-8"))
    src = team.source(person)
    if not src:
        return False
    now = time.time() if now is None else now
    control = control_folder(person)
    with locked(team_path(control).with_suffix(".lock")):
        before = team.read(control)
        kept = before if before.get("source") == src else {"source": src, "settings": {}}
        new = dict(kept)
        try:
            sha = ""
            if "repo" in src:
                text, sha = _from_repo(src, control, kept)
            else:
                text = _from_path(src, path.parent)
            mark = kept.get("mark", "") if text is None else hashlib.sha256(text.encode()).hexdigest()
            if text is None or mark == kept.get("mark"):
                new |= {"sha": sha} if sha else {}
                if not kept.get("broken"):
                    new["error"] = ""
            else:
                new |= {"mark": mark, "sha": sha, "broken": False, "error": ""}
                try:
                    settings, ignored = parse(text)
                except Refused as e:
                    new |= {"broken": True, "error": str(e)}
                else:
                    changed = differences(kept.get("settings", {}), settings) if kept.get("at") else []
                    new |= {"settings": settings, "ignored": ignored}
                    if changed:
                        new |= {"changed": changed, "changed_at": now}
                    if changed or not kept.get("at"):
                        new["at"] = now
        except Unreadable as e:
            new["error"] = str(e)
        if new == before:
            return False
        write_atomic(team_path(control), json.dumps(new) + "\n")
    return True


def first(config: str | Path) -> None:
    """Read a team file that was never read, such as one [team] has only just named."""
    person = tomllib.loads(Path(config).read_text(encoding="utf-8"))
    if (src := team.source(person)) and team.read(control_folder(person)).get("source") != src:
        tend(config)


def export(config: str | Path) -> tuple[str, list[str]]:
    """(a team file of the settings in use here, the names left out because a team can't use them)."""
    person = tomllib.loads(Path(config).read_text(encoding="utf-8"))
    used = applied(person)
    repos = _repos(used)
    found: dict = {}
    left = []
    for name in team.SHARED:
        value = team.held(used, name)
        if value in (None, "", [], {}):
            continue
        try:
            if any(one.startswith(("/", "~", "file:")) for one in _strings(value)):
                raise Refused("it is a path of this computer")
            said = _value(name, value, repos)
        except Refused:
            left.append(name)
            continue
        if said is not None:
            team.put(found, name, said)
    fixed = team.held(used, team.LOCKS)
    if isinstance(fixed, list) and (shared := [one for one in fixed if one in team.SHARED]):
        team.put(found, team.LOCKS, shared)
    return (toml(found) if found else ""), left
