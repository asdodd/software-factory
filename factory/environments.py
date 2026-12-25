"""Look at the environments in factory.toml every few minutes, and keep what was found.

    python3 -B -m factory.environments --config factory.toml     (looks once, now, and prints it)

It reads and never changes an environment. The supervisor's loop starts a look when one is due, as a program of
its own, so that a slow answer holds nothing up. The Environments page shows the result.
"""

import argparse
import json
import subprocess
import sys
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from pathlib import Path

from factory.config import load_config
from factory.probing import BAD, OK, UNKNOWN, WARN, Check, Result, Unknown, probes
from factory.store import environments_dir, locked, write_atomic
from factory.version import KIT

EVERY_MINUTES, KEEP_DAYS, AT_ONCE = 5, 14, 8
ORDER = (BAD, UNKNOWN, WARN, OK)


def settings(cfg: dict) -> dict:
    return {"every_minutes": EVERY_MINUTES, "keep_days": KEEP_DAYS, "list": [], **cfg.get("environments", {})}


def checks(cfg: dict) -> list[Check]:
    found = []
    for one in settings(cfg)["list"]:
        for given in one.get("checks", []):
            merged = {**one.get("defaults", {}), **given}
            kind = str(merged.get("kind", ""))
            found.append(Check(str(one.get("name", "Environment")), kind, str(merged.get("name", kind)), merged))
    return found


def _look(check: Check) -> list[Result]:
    known = probes()
    if check.kind not in known:
        return [Result(check.name, UNKNOWN, f"There is no kind {check.kind!r}. There are: {', '.join(known)}")]
    try:
        return known[check.kind](check)
    except Unknown as e:
        return [Result(check.name, UNKNOWN, str(e))]
    except Exception as e:
        return [Result(check.name, UNKNOWN, f"{type(e).__name__}: {e}")]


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
    """Run every check, and save what it found. `since` is when a thing got the status it has."""
    now = time.time() if now is None else now
    cfg = load_config(config)
    folder = environments_dir(cfg["supervisor"]["state_dir"])
    asked = checks(cfg)
    with ThreadPoolExecutor(AT_ONCE) as pool:
        answers = list(pool.map(_look, asked))
    before = {_name(one): one for one in latest(Path(cfg["supervisor"]["state_dir"])).get("results", [])}
    results = []
    for check, found in zip(asked, answers, strict=True):
        for result in found:
            one = {"environment": check.environment, "check": check.name, "kind": check.kind, **asdict(result)}
            last = before.get(_name(one), {})
            one["since"] = last["since"] if last.get("status") == result.status else now
            one["repo"] = str(check.settings.get("repo", ""))
            results.append(one)
    write_atomic(folder / "now.json", json.dumps({"at": now, "results": results}) + "\n")
    with open(folder / f"{time.strftime('%Y-%m-%d', time.gmtime(now))}.jsonl", "a") as log:
        log.write(
            json.dumps({"at": now, "of": {_name(one): [one["status"], one["metrics"]] for one in results}}) + "\n"
        )
    for old_day in sorted(folder.glob("*.jsonl"))[: -max(1, int(settings(cfg)["keep_days"]))]:
        old_day.unlink()
    return results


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
    if not checks(load_config(config)):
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
