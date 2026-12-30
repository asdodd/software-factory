"""Look at the environments in factory.toml every few minutes, and keep what was found.

    python3 -B -m factory.environments --config factory.toml     (looks once, now, and prints it)

It reads and never changes an environment. The supervisor's loop starts a look when one is due, as a program of
its own, so that a slow answer holds nothing up. The Monitoring pages show the result.
"""

import argparse
import json
import math
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Iterator, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace
from pathlib import Path

from factory import env_keys, keeper
from factory.config import load_config
from factory.probing import BAD, OK, UNKNOWN, WARN, Check, KeysRefused, Result, Unknown, probes
from factory.store import environments_dir, locked, write_atomic
from factory.version import KIT

EVERY_MINUTES, KEEP_DAYS, AT_ONCE = 5, 14, 8
ORDER = (BAD, UNKNOWN, WARN, OK)
SAMPLE = """[environments]
every_minutes = 5

[[environments.list]]
name = "Test"
defaults = { region = "us-east-1", profile = "test" }

[[environments.list.checks]]
kind = "aws-alarms"

[[environments.list.checks]]
kind = "web"
name = "Portal answers"
url = "https://test.example.com/health"
"""


def settings(cfg: dict) -> dict:
    """[environments] with the standard values filled in. A ValueError says what in it can't be used."""
    given = cfg.get("environments", {})
    if not isinstance(given, dict):
        raise ValueError("[environments] should be a section")
    found = {"every_minutes": EVERY_MINUTES, "keep_days": KEEP_DAYS, "list": [], **given}
    for name in ("every_minutes", "keep_days"):
        if isinstance(found[name], bool) or not isinstance(found[name], int | float) or not found[name] > 0:
            raise ValueError(f"[environments] {name} should be a number above 0")
    if not _tables(found["list"]):
        raise ValueError("each environment should start with [[environments.list]]")
    for one in found["list"]:
        if not _tables(one.get("checks", [])):
            raise ValueError("each check should start with [[environments.list.checks]]")
        if not isinstance(one.get("defaults", {}), dict):
            raise ValueError('an environment\'s defaults should look like { region = "us-east-1" }')
    return found


def _tables(value: object) -> bool:
    return isinstance(value, list) and all(isinstance(one, dict) for one in value)


def checks(cfg: dict) -> list[Check]:
    found = []
    for one in settings(cfg)["list"]:
        for given in one.get("checks", []):
            merged = {**one.get("defaults", {}), **given}
            kind = str(merged.get("kind", ""))
            found.append(Check(str(one.get("name", "Environment")), kind, str(merged.get("name", kind)), merged))
    return found


def _look(check: Check) -> list[Result]:
    keyed = _keyed(check)
    return [replace(_scrubbed(one, check.keys), keyed=keyed) for one in _asked(check)]


def _keyed(check: Check) -> bool:
    if check.kind.startswith("aws-"):
        return env_keys.signs_in(check.keys)
    return check.kind == "command" and env_keys.listed(check.settings, check.keys)


def _scrubbed(one: Result, keys: Mapping[str, str]) -> Result:
    """A program may print what it was given."""
    if not keys:
        return one
    return replace(
        one,
        name=env_keys.scrub(one.name, keys),
        detail=env_keys.scrub(one.detail, keys),
        link=env_keys.scrub(one.link, keys),
        metrics={env_keys.scrub(name, keys): value for name, value in one.metrics.items()},
    )


def _asked(check: Check) -> list[Result]:
    known = probes()
    if check.kind not in known:
        return [Result(check.name, UNKNOWN, f"There is no kind {check.kind!r}. There are: {', '.join(known)}")]
    try:
        return known[check.kind](check)
    except Unknown as e:
        return [Result(check.name, UNKNOWN, str(e), refused=isinstance(e, KeysRefused))]
    except Exception as e:
        return [Result(check.name, UNKNOWN, f"{type(e).__name__}: {e}")]


def _with_keys(control: str, check: Check) -> list[Result]:
    values, why = env_keys.given(control, check.environment, check.kind, check.settings)
    if why:
        return [Result(check.name, UNKNOWN, why)]
    every = env_keys.secrets_of(control, check.environment)
    return [_scrubbed(one, every) for one in _look(replace(check, keys=values))]


def _of(check: Check) -> str:
    return json.dumps([check.environment, check.kind, check.name, check.settings], sort_keys=True, default=str)


def ran_for(config: str, environment: str) -> list[dict]:
    """What the checks of one environment find, asked for by another process of the one that holds its keys."""
    cfg = load_config(config)
    control = cfg["supervisor"]["control_dir"]
    mine = [one for one in checks(cfg) if one.environment == environment]
    with ThreadPoolExecutor(AT_ONCE) as pool:
        found = list(pool.map(lambda one: _with_keys(control, one), mine))
    return [{"of": _of(one), "results": [asdict(r) for r in results]} for one, results in zip(mine, found, strict=True)]


def _answers(control: str, asked: list[Check]) -> list[list[Result]]:
    """Each check's results. One whose keys another process holds is run there."""
    elsewhere = {
        one.environment
        for one in asked
        if env_keys.given(control, one.environment, one.kind, one.settings)[1] == env_keys.LOST
    }
    there = {}
    for environment in elsewhere:
        said = keeper.ask(control, {"do": "look", "environment": environment}) or {}
        there.update({one["of"]: [Result(**r) for r in one["results"]] for one in said.get("found", [])})
    with ThreadPoolExecutor(AT_ONCE) as pool:
        return list(pool.map(lambda one: there[_of(one)] if _of(one) in there else _with_keys(control, one), asked))


def _apart(results: list[Result]) -> list[Result]:
    """No two of a check have the same name, because their history is kept by name."""
    seen: Counter[str] = Counter()
    found = []
    for one in results:
        seen[one.name] += 1
        numbers = {name: value for name, value in one.metrics.items() if math.isfinite(value)}
        name = f"{one.name} ({seen[one.name]})" if seen[one.name] > 1 else one.name
        found.append(replace(one, name=name, metrics=numbers))
    return found


def _name(one: dict) -> str:
    return f"{one['environment']}|{one['check']}|{one['name']}"


def _read(path: Path) -> dict:
    try:
        found = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def latest(state: Path) -> dict:
    """{at, results: [{environment, check, kind, name, status, detail, link, metrics, since}]}, or empty."""
    return _read(environments_dir(state) / "now.json")


def look(config: str, now: float | None = None) -> list[dict]:
    """Run every check, and save what it found. `since` is when a thing got the status it has.

    A look that can't tell doesn't count as a change: `known` keeps what each thing last was, for `keep_days`.
    """
    now = time.time() if now is None else now
    cfg = load_config(config)
    folder = environments_dir(cfg["supervisor"]["state_dir"])
    control = cfg["supervisor"]["control_dir"]
    held = env_keys.load(control)
    asked = checks(cfg)
    answers = _answers(control, asked)
    kept = float(settings(cfg)["keep_days"]) * 86400
    before = latest(Path(cfg["supervisor"]["state_dir"]))
    known = {name: one for name, one in before.get("known", {}).items() if now - one[2] < kept}
    results = []
    for check, found in zip(asked, answers, strict=True):
        for result in _apart(found):
            one = {"environment": check.environment, "check": check.name, "kind": check.kind, **asdict(result)}
            status, since, _ = known.get(_name(one), ("", now, now))
            one["since"] = since if status == result.status else now
            if result.status != UNKNOWN or status in ("", UNKNOWN):
                known[_name(one)] = (result.status, one["since"], now)
            one["repo"] = str(check.settings.get("repo", ""))
            results.append(one)
    env_keys.judge(control, _verdicts(results, held), now)
    write_atomic(folder / "now.json", json.dumps({"at": now, "results": results, "known": known}) + "\n")
    with open(folder / f"{time.strftime('%Y-%m-%d', time.gmtime(now))}.jsonl", "a") as log:
        log.write(
            json.dumps({"at": now, "of": {_name(one): [one["status"], one["metrics"]] for one in results}}) + "\n"
        )
    for old_day in sorted(folder.glob("*.jsonl"))[: -max(1, int(settings(cfg)["keep_days"]))]:
        old_day.unlink()
    return results


def _verdicts(results: list[dict], held: Mapping[str, env_keys.Held]) -> dict[str, str]:
    """Whether each environment's keys were accepted, by the checks that were given them."""
    found = {}
    for name in held:
        used = [one for one in results if one["environment"] == name and one["keyed"]]
        if any(one["refused"] for one in used):
            found[name] = env_keys.REFUSED
        elif any(_worked(one) for one in used):
            found[name] = env_keys.ACCEPTED
    return found


def _worked(one: dict) -> bool:
    """AWS answering with a problem still accepted the keys. A command of one's own that fails may not have."""
    return one["status"] in ((OK, WARN) if one["kind"] == "command" else (OK, WARN, BAD))


def history(state: Path, since: float, now: float) -> Iterator[tuple[float, dict[str, list]]]:
    """(when, {environment|check|name: [status, metrics]}) of each look, oldest first."""
    day = since - since % 86400
    while day <= now:
        path = environments_dir(state) / f"{time.strftime('%Y-%m-%d', time.gmtime(day))}.jsonl"
        for line in path.read_text().splitlines() if path.exists() else []:
            try:
                one = json.loads(line)
            except ValueError:
                continue
            if one["at"] >= since:
                yield one["at"], one["of"]
        day += 86400


def tend(config: str, now: float | None = None, asked: bool = False) -> subprocess.Popen | None:
    """Start a look when one is due, or when a person asked for it. None when none was needed."""
    now = time.time() if now is None else now
    cfg = load_config(config)
    state, every = Path(cfg["supervisor"]["state_dir"]), float(settings(cfg)["every_minutes"]) * 60
    if not checks(cfg) or not (asked or now - latest(state).get("at", 0) >= every):
        return None
    with locked(environments_dir(state) / "look.lock", wait=False) as free:
        if not free:
            return None
    return subprocess.Popen(
        [sys.executable, "-B", "-m", "factory.environments", "--config", str(Path(config).resolve()), "--quiet"],
        cwd=KIT,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        start_new_session=True,
    )


def command(config: str) -> str:
    try:
        named = checks(load_config(config))
    except ValueError as e:
        raise SystemExit(str(e)) from e
    if not named:
        raise SystemExit("factory.toml names no environments")
    return "Checking. What it finds shows here in a moment." if tend(config, asked=True) else "A look is running."


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Look at the environments once, now.")
    parser.add_argument("--config", default="factory.toml")
    parser.add_argument("--quiet", action="store_true", help="save what is found, and print nothing")
    args = parser.parse_args(argv)
    state = load_config(args.config)["supervisor"]["state_dir"]
    with locked(environments_dir(state) / "look.lock", wait=False) as mine:
        if not mine:
            raise SystemExit("a look is running already")
        found = look(args.config)
    if args.quiet:
        return 0
    for one in sorted(found, key=lambda one: ORDER.index(one["status"])):
        print(f"{one['status']:8}{one['environment']}: {one['name']} ({one['check']}) {one['detail']}")
    print(f"{len(found)} looked at" if found else "factory.toml names no environments")
    return 1 if any(one["status"] == BAD for one in found) else 0


if __name__ == "__main__":
    sys.exit(main())
