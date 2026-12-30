"""Add, change and remove the environments in factory.toml, as a person does on the Environment Settings page.

Only the lines of what changes are touched, so comments and order stay. A kind of check can be written here when its
probe declares its settings. `command`, and the `aws` program a check runs, stay in the file.
"""

import json
import os
import tomllib
from collections.abc import Callable, Iterable, Iterator, Mapping
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from factory import env_keys, environments, knobs
from factory.config import load_config
from factory.hook import FACTORY_RUN
from factory.probing import NAMES, NUMBER, PAIRS, UNKNOWN, Check, Field, Missing, Unknown, fields_of, probes
from factory.setup import Refused, key_text, value_text
from factory.store import locked

GOOD, UNSURE, BAD = "good", "unsure", "bad"
LIST = ("environments", "list")
CHECKS = (*LIST, "checks")
REPO = Field("repo", "Repo", shared=True, hint="portal")
UNSAFE = ("file://", "fileb://", "@=")
STALE = "factory.toml has changed. Try again."
BY_HAND = "factory.toml is written in a way this page can't change safely. Change it by hand."


def kinds() -> dict[str, tuple[Field, ...]]:
    """The kinds of check the page can write, and what each needs."""
    return {kind: found for kind, probe in sorted(probes().items()) if (found := fields_of(probe)) is not None}


def shared_fields() -> tuple[Field, ...]:
    found = {one.name: one for fields in kinds().values() for one in fields if one.shared}
    return (*found.values(), REPO)


def _text(field: Field, said: str) -> str:
    said = said.strip()
    if said.startswith("-") or any(part in said.lower() for part in UNSAFE):
        raise Refused(f"{field.title} can't start with - or hold {', '.join(UNSAFE)}.")
    return said


def _value(field: Field, said: Any) -> Any:
    """What a person typed, as the setting's value. None leaves the setting out."""
    if not isinstance(said, str):
        raise Refused(f"{field.title} should be text.")
    if not said.strip():
        return None
    if field.kind == NUMBER:
        try:
            number = float(said)
        except ValueError:
            raise Refused(f"{field.title} should be a number.") from None
        if not abs(number) < 1e12:
            raise Refused(f"{field.title} should be a number.")
        return int(number) if number.is_integer() else number
    if field.kind == NAMES:
        return [_text(field, one) for one in said.split(",") if one.strip()] or None
    if field.kind == PAIRS:
        pairs = {}
        for part in filter(str.strip, said.split(",")):
            name, found, value = part.partition("=")
            if not found or not name.strip() or not value.strip():
                raise Refused(f"{field.title} should look like name=value, with commas between them.")
            pairs[_text(field, name)] = _text(field, value)
        return pairs or None
    return _text(field, said)


def _values(fields: Iterable[Field], said: object) -> dict[str, Any]:
    """Only the settings that are asked for can be given, whatever else was sent."""
    known = {one.name: one for one in fields}
    if not isinstance(said, dict) or set(said) - set(known):
        raise Refused("That isn't a setting of this.")
    return {name: _value(known[name], value) for name, value in said.items()}


def _name(said: object, taken: Iterable[str], what: str) -> str:
    name = said.strip() if isinstance(said, str) else ""
    if not name or "|" in name or not name.isprintable():
        raise Refused(f"{what} needs a name, without |.")
    if name in taken:
        raise Refused(f"There is already one called {name}.")
    return name


class File:
    """factory.toml as its lines, and where each table of the environments is in them."""

    def __init__(self, text: str) -> None:
        self.read(text)

    def read(self, text: str) -> None:
        self.lines = text.splitlines()
        self.tables: list[tuple[int, tuple[str, ...], int]] = []
        """(its header's line, its path, the line after its last one that isn't empty or a comment)"""
        at = 0
        while at < len(self.lines):
            header = knobs._header(self.lines[at])
            if header is not None:
                self.tables.append((at, header, at + 1))
                at += 1
                continue
            said = self.lines[at].strip()
            end = knobs._end(self.lines, at) if said and not said.startswith("#") else at + 1
            if said and not said.startswith("#") and self.tables:
                self.tables[-1] = (*self.tables[-1][:2], end)
            at = end

    def span(self, path: tuple[str, ...], number: int, within: tuple[int, int] | None = None) -> tuple[int, int]:
        """The lines of the nth [[path]] and of the tables inside it."""
        low, high = within or (0, len(self.lines))
        marked = (*path, "[]")
        found = [at for at, (start, header, _) in enumerate(self.tables) if header == marked and low <= start < high]
        if not 0 <= number < len(found):
            raise Refused(BY_HAND)
        first = found[number]
        start, _, end = self.tables[first]
        for _, header, last in self.tables[first + 1 :]:
            if header == marked or header[: len(path)] != path or len(header) <= len(path):
                break
            end = last
        return start, end

    def body(self, start: int) -> tuple[int, int]:
        """The lines of the table whose header is at `start`, up to the next table."""
        [end] = [last for at, _, last in self.tables if at == start]
        return start + 1, end

    def set(self, start: int, path: tuple[str, ...], end: int, key: str, value: Any) -> int:
        """Set one key of the table at `start`, whose span ends at `end`. Returns how many lines that added."""
        inner = [at for at, header, _ in self.tables if start < at < end and header == (*path, key)]
        before = len(self.lines)
        if inner:
            self.cut(inner[0], self.body(inner[0])[1])
        first, last = self.body(start)
        self.lines[first:last] = knobs.edit_table(self.lines[first:last], key, value)
        self.read("\n".join(self.lines))
        return len(self.lines) - before

    def cut(self, start: int, end: int) -> None:
        del self.lines[start:end]
        while 0 < start < len(self.lines) and not self.lines[start - 1].strip() and not self.lines[start].strip():
            del self.lines[start]
        if start == len(self.lines):
            while self.lines and not self.lines[-1].strip():
                del self.lines[-1]
        self.read("\n".join(self.lines))

    def add(self, at: int, header: str, table: Mapping[str, Any]) -> None:
        new = [header, *(f"{key_text(k)} = {value_text(v)}" for k, v in table.items() if v is not None)]
        if at and self.lines[at - 1].strip():
            new.insert(0, "")
        if at < len(self.lines) and self.lines[at].strip():
            new.append("")
        self.lines[at:at] = new
        self.read("\n".join(self.lines))

    def text(self) -> str:
        return "\n".join(self.lines) + "\n"


def _picked(items: list, number: object) -> int:
    if not isinstance(number, int) or isinstance(number, bool) or not 0 <= number < len(items):
        raise Refused(STALE)
    return number


def _environment(listed: list[dict], asked: dict) -> int:
    at = _picked(listed, asked.get("env"))
    if str(listed[at].get("name", "Environment")) != asked.get("was"):
        raise Refused(STALE)
    return at


def _merged(one: dict, check: dict) -> dict:
    return {**one.get("defaults", {}), **check}


def _with_changes(table: dict, changes: Mapping[str, Any]) -> dict:
    return {k: v for k, v in {**table, **changes}.items() if v is not None}


def _check_changes(one: dict, asked: dict) -> tuple[int | None, dict, dict]:
    """(which check, or None for a new one, what changes in it, how it is then)"""
    listed = one.get("checks", [])
    at = None if asked.get("check") is None else _picked(listed, asked["check"])
    old = {} if at is None else listed[at]
    kind = str(_merged(one, old).get("kind", "")) if at is not None else asked.get("kind")
    fields = kinds().get(str(kind))
    if fields is None:
        raise Refused("This kind of check is set in factory.toml only.")
    if at is not None and asked.get("kind") != kind:
        raise Refused(STALE)
    given = dict(asked.get("values") or {})
    name = given.pop("name", None)
    changes = _values(fields, given)
    if name is not None:
        others = [str(c.get("name", c.get("kind", ""))) for i, c in enumerate(listed) if i != at]
        changes = {"name": _name(name, others, "A check") if str(name).strip() else None, **changes}
    if at is None:
        changes = {"kind": kind, **changes}
    new = _with_changes(old, changes)
    for field in fields:
        if field.needed and field.name not in _merged(one, new):
            raise Refused(f"{field.title} can't be empty.")
    return at, {k: v for k, v in changes.items() if old.get(k) != v}, new


def _run(environment: str, settings: dict, control: str = "") -> tuple[str, str]:
    """One check, once. Good when what it names is there, however that is doing."""
    kind = str(settings.get("kind", ""))
    keys, lost = env_keys.given(control, environment, kind, settings) if control else ({}, "")
    if lost:
        return UNSURE, f"Can't check now. {lost}"
    check = Check(environment, kind, str(settings.get("name", kind)), settings, keys)
    state, why = _tried(kind, check)
    return state, env_keys.scrub(why, keys)


def _tried(kind: str, check: Check) -> tuple[str, str]:
    try:
        found = probes()[kind](check)
    except Missing as e:
        return BAD, str(e)
    except Unknown as e:
        return UNSURE, f"Can't check now: {e}"
    except Exception as e:
        return UNSURE, f"Can't check now: {type(e).__name__}: {e}"
    if missing := [one for one in found if one.missing]:
        return BAD, "; ".join(f"{one.name}: {one.detail}" for one in missing[:3])
    if not found or all(one.status == UNKNOWN for one in found):
        why = found[0].detail if found else "nothing was found"
        return UNSURE, f"Can't check now: {why}"
    return GOOD, found[0].detail if len(found) == 1 else f"Found {len(found)}."


def _shared_said(one: dict, changes: Mapping[str, Any], control: str = "") -> tuple[str, str]:
    """The environment's checks with new shared values. Bad when a value stops a check that worked before, or when no
    check it reaches works with it. A check that was broken already doesn't stand in the way by itself."""
    name, known = str(one.get("name", "Environment")), kinds()
    defaults = one.get("defaults", {})
    reached = []
    for check in one.get("checks", []):
        kind = str(_merged(one, check).get("kind", ""))
        if any(f.shared and f.name in changes and f.name not in check for f in known.get(kind, ())):
            reached.append(({**defaults, **check}, {**_with_changes(defaults, changes), **check}))
    if not reached:
        return GOOD, ""
    with ThreadPoolExecutor(environments.AT_ONCE) as pool:
        said = list(pool.map(lambda settings: _run(name, settings, control), [new for _, new in reached]))
        failed = [at for at, (state, _) in enumerate(said) if state == BAD]
        before = list(pool.map(lambda at: _run(name, reached[at][0], control)[0], failed))
    broken = [at for at, state in zip(failed, before, strict=True) if state != BAD]
    if not broken and len(failed) == len(said):
        broken = failed
    if broken:
        settings, why = reached[broken[0]][1], said[broken[0]][1]
        return BAD, f"{settings.get('name', settings.get('kind'))}: {why}"
    why = next((why for state, why in said if state != GOOD), "")
    return (UNSURE, why) if why else (GOOD, f"{len(said)} checks work.")


def _read(config: str, asked: str) -> tuple[Path, str, dict, dict, list[dict]]:
    if os.environ.get(FACTORY_RUN):
        raise SystemExit("only a person changes the factory's settings")
    try:
        wanted = json.loads(asked)
    except ValueError:
        wanted = None
    if not isinstance(wanted, dict):
        raise Refused("That isn't a change.")
    path = Path(config).resolve()
    text = path.read_text(encoding="utf-8")
    cfg = tomllib.loads(text)
    try:
        listed = environments.settings(cfg)["list"]
    except ValueError as e:
        raise Refused(str(e)) from e
    return path, text, cfg, wanted, listed


def _control(config: str | Path) -> str:
    return load_config(config)["supervisor"]["control_dir"]


def _apply(text: str, listed: list[dict], asked: dict, control: str) -> tuple[str, list[dict], str]:
    """(the file's new text, what its list then holds, what to tell the person). Raises Refused."""
    file, new = File(text), [dict(one) for one in listed]
    what = asked.get("do")
    names = [str(one.get("name", "Environment")) for one in listed]
    if what == "add":
        name = _name(asked.get("name"), names, "An environment")
        end = file.span(LIST, len(listed) - 1)[1] if listed else len(file.lines)
        file.add(end, "[[environments.list]]", {"name": name})
        return file.text(), [*new, {"name": name}], f"Added {name}."
    at = _environment(listed, asked)
    one, was = new[at], names[at]
    start, end = file.span(LIST, at)
    if what == "rename":
        name = _name(asked.get("name"), [n for i, n in enumerate(names) if i != at], "An environment")
        file.set(start, LIST, end, "name", name)
        one["name"] = name
        return file.text(), new, f"Renamed {was} to {name}."
    if what == "remove":
        file.cut(start, end)
        del new[at]
        return file.text(), new, f"Removed {was}."
    if what == "shared":
        changes = _values(shared_fields(), asked.get("values"))
        old = one.get("defaults", {})
        changes = {k: v for k, v in changes.items() if old.get(k) != v}
        state, why = _shared_said(one, changes, control)
        if state == BAD:
            raise Refused(why)
        if changes:
            one["defaults"] = _with_changes(old, changes)
            inner = [s for s, header, _ in file.tables if start < s < end and header == (*LIST, "defaults")]
            if inner:
                for key, value in changes.items():
                    first, last = file.body(inner[0])
                    file.lines[first:last] = knobs.edit_table(file.lines[first:last], key, value)
                    file = File(file.text())
            else:
                file.set(start, LIST, end, "defaults", one["defaults"] or None)
            if not one["defaults"]:
                del one["defaults"]
        return file.text(), new, f"Saved what {was} shares."
    checks = list(one.get("checks", []))
    if what == "drop":
        number = _picked(checks, asked.get("check"))
        gone = checks.pop(number)
        file.cut(*file.span(CHECKS, number, (start, end)))
        said = f"Removed {gone.get('name', gone.get('kind', 'the check'))}."
    elif what == "check":
        which, changes, check = _check_changes(one, asked)
        state, why = _run(was, _merged(one, check), control)
        if state == BAD:
            raise Refused(why)
        if which is None:
            file.add(end, "[[environments.list.checks]]", changes)
            checks.append(check)
        else:
            for key, value in changes.items():
                first, last = file.span(CHECKS, which, file.span(LIST, at))
                file.set(first, CHECKS, last, key, value)
            checks[which] = check
        said = f"Saved {check.get('name', check.get('kind'))}."
    else:
        raise Refused("That isn't a change.")
    one["checks"] = checks
    if not checks:
        del one["checks"]
    return file.text(), new, said


def _meaning(cfg: dict) -> dict:
    """Without empty tables and lists, which mean nothing."""
    if not isinstance(cfg, dict):
        return cfg
    found = {}
    for key, value in cfg.items():
        if isinstance(value, dict):
            value = _meaning(value)
        elif isinstance(value, list):
            value = [_meaning(one) for one in value]
        if value not in ({}, []):
            found[key] = value
    return found


def _as_text(value: Any) -> Any:
    """A value an agent gave, as a person would have typed it."""
    if isinstance(value, list):
        return ", ".join(map(str, value))
    if isinstance(value, dict):
        return ", ".join(f"{name}={one}" for name, one in value.items())
    return str(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else value


def _check_name(one: dict, check: dict) -> str:
    merged = _merged(one, check)
    return str(merged.get("name", merged.get("kind", "")))


def _asks(listed: list[dict], name: str, value: Any) -> Iterator[Callable[[list[dict]], dict]]:
    """The changes that one proposed environment asks for, each made against the list as it is by then."""
    if not isinstance(value, dict) or set(value) - {"shared", "checks"}:
        raise Refused("A proposal holds shared values and checks.")
    shared, checks = value.get("shared") or {}, value.get("checks") or []
    if not isinstance(shared, dict) or not isinstance(checks, list) or not all(isinstance(c, dict) for c in checks):
        raise Refused("A proposal holds shared values and checks.")

    def place(now: list[dict]) -> int:
        return [str(one.get("name", "Environment")) for one in now].index(name)

    if name not in [str(one.get("name", "Environment")) for one in listed]:
        yield lambda now: {"do": "add", "name": name}
    if shared:
        given = {key: _as_text(said) for key, said in shared.items()}
        yield lambda now: {"do": "shared", "env": place(now), "was": name, "values": given}
    for check in checks:

        def ask(now: list[dict], check: dict = check) -> dict:
            one = now[place(now)]
            names = [_check_name(one, old) for old in one.get("checks", [])]
            wanted = str(check.get("name") or check.get("kind", ""))
            at = names.index(wanted) if wanted in names else None
            kind = check.get("kind") or (None if at is None else _merged(one, one["checks"][at]).get("kind"))
            values = {key: _as_text(said) for key, said in check.items() if key not in ("kind", "name")}
            if at is None:
                values["name"] = wanted
            return {"do": "check", "env": place(now), "was": name, "check": at, "kind": kind, "values": values}

        yield ask


def proposal(listed: list[dict], name: str, value: Any) -> dict:
    """A proposed environment, with its values as text, once each can be written. Runs no check. Raises Refused."""
    name = _name(name, [], "An environment")
    now = [dict(one) for one in listed]
    for make in _asks(listed, name, value):
        asked = make(now)
        if asked["do"] == "add":
            now.append({"name": name})
            continue
        one = now[asked["env"]]
        if asked["do"] == "shared":
            changes = _values(shared_fields(), asked["values"])
            one["defaults"] = _with_changes(one.get("defaults", {}), changes)
            continue
        which, _, check = _check_changes(one, asked)
        checks = list(one.get("checks", []))
        checks[len(checks) if which is None else which : None if which is None else which + 1] = [check]
        one["checks"] = checks
    shared = {key: _as_text(said) for key, said in (value.get("shared") or {}).items()}
    checks = [{key: _as_text(said) for key, said in check.items()} for check in value.get("checks") or []]
    return {**({"shared": shared} if shared else {}), **({"checks": checks} if checks else {})}


def save_all(config: str, asked: str) -> str:
    """Save proposed environments, {name: {"shared", "checks"}}, all of them or none. Each check is run first."""
    try:
        with locked(Path(config).resolve().with_name(f"{Path(config).resolve().name}.bak-lock")):
            path, before, cfg, wanted, listed = _read(config, asked)
            control = _control(path)
            text, new = before, listed
            for name, value in wanted.items():
                for make in _asks(new, name, value):
                    text, new, _ = _apply(text, new, make(new), control)
            _write(path, before, text, cfg, new)
    except Refused as e:
        raise SystemExit(f"Nothing was saved: {e}") from e
    return f"Saved {', '.join(wanted)}."


def _write(path: Path, before: str, text: str, cfg: dict, listed: list[dict]) -> None:
    expected = {**cfg, "environments": {**cfg.get("environments", {}), "list": listed}}
    try:
        kept = _meaning(tomllib.loads(text)) == _meaning(expected)
    except tomllib.TOMLDecodeError:
        kept = False
    if not kept:
        raise Refused(BY_HAND)
    knobs.replace(path, before, text)


def command(config: str, asked: str) -> str:
    """Make one change, such as {"do": "rename", "env": 0, "was": "Test", "name": "Staging"}."""
    try:
        with locked(Path(config).resolve().with_name(f"{Path(config).resolve().name}.bak-lock")):
            path, before, cfg, wanted, listed = _read(config, asked)
            control = _control(path)
            text, new, said = _apply(before, listed, wanted, control)
            _write(path, before, text, cfg, new)
            if wanted.get("do") == "remove":
                env_keys.forget(control, str(listed[wanted["env"]].get("name", "Environment")))
            elif wanted.get("do") == "rename":
                env_keys.rename(control, wanted["was"], str(new[wanted["env"]]["name"]))
    except Refused as e:
        raise SystemExit(str(e)) from e
    return said


def check(config: str, asked: str) -> str:
    """What {"do": "check"} or {"do": "shared"} would find, without saving. JSON {"state", "why"}."""
    try:
        _, _, _, wanted, listed = _read(config, asked)
        at = _environment(listed, wanted)
        one = listed[at]
        control = _control(config)
        if wanted.get("do") == "shared":
            changes = _values(shared_fields(), wanted.get("values"))
            state, why = _shared_said(one, changes, control)
        else:
            _, _, settings = _check_changes(one, wanted)
            state, why = _run(str(one.get("name", "Environment")), _merged(one, settings), control)
    except Refused as e:
        state, why = BAD, str(e)
    return json.dumps({"state": state, "why": why})


def keys(config: str, asked: str) -> str:
    """Take or forget an environment's pasted keys. `asked` holds them, so it comes from the board itself, never
    as a program's argument: {"do": "set", "env": "Test", "text": "export ..."}."""
    try:
        _, _, _, wanted, listed = _read(config, asked)
        if wanted.get("do") == "seen":
            env_keys.old_seen(_control(config))
            return "Noted."
        name = str(wanted.get("env"))
        found = [one for one in listed if str(one.get("name", "Environment")) == name]
        if not found:
            raise Refused(STALE)
        control = _control(config)
        if wanted.get("do") == "forget":
            env_keys.forget(control, name)
            said = f"Forgot the keys of {name}."
        elif wanted.get("do") == "set" and isinstance(wanted.get("text"), str):
            names: set[str] = set().union(*(env_keys.allowed(one) for one in found))
            values = env_keys.parse(wanted["text"], names)
            mine = [c for c in environments.checks(load_config(config)) if c.environment == name]
            env_keys.save(control, name, values, [(c.kind, c.settings) for c in mine])
            said = f"Saved {len(values)} of {name}'s keys. Checking whether they work."
        else:
            raise Refused("That isn't a change.")
    except (Refused, env_keys.Refused) as e:
        raise SystemExit(str(e)) from e
    if wanted["do"] == "set":
        environments.tend(config, asked=True)
    return said
