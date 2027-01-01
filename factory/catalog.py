"""The models that can be used here and the efforts each one offers, as the tools themselves list them.

    python3 -B -m factory.catalog --config factory.toml

No model is asked and no request to one is made. Three places are read, and what they say is put together:

- The program in [agent] first. Claude Code gives its list when a program starts it, before any prompt
  (https://code.claude.com/docs/en/agent-sdk/typescript, `supportedModels`), and `codex debug models` prints Codex's.
- The Claude API's list, if ANTHROPIC_API_KEY is set (https://platform.claude.com/docs/en/api/models/list).
- What the provider's limits name (factory/limits.py).

The supervisor looks once a day, and Import Models on Settings looks now. The answer is kept in models.json. A model
that its tool stopped listing is noted there, and taken out of the ranking in factory.toml.
"""

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from typing import NotRequired, TypedDict

from factory import env_keys, model_access
from factory.anthropic import VERSION
from factory.choosing import EFFORTS, program
from factory.config import DEFAULT_AGENT, applied, load_config
from factory.hook import FACTORY_RUN
from factory.remote import NotFound, Rest
from factory.store import catalog_path, read_limits, write_atomic
from factory.tracker import ServiceError

EVERY_SECONDS = 86400
RETRY_SECONDS = 3600
TIMEOUT_SECONDS = 45
KEY = "ANTHROPIC_API_KEY"
PROVIDER = "your provider's limits"
ASK_CLAUDE = {"type": "control_request", "request_id": "models", "request": {"subtype": "initialize", "hooks": None}}
CLAUDE_FLAGS = [
    "-p",
    "--input-format",
    "stream-json",
    "--output-format",
    "stream-json",
    "--verbose",
    "--no-session-persistence",
    "--strict-mcp-config",
    "--safe-mode",
]
LINES = ("mythos", "fable", "opus", "sonnet", "haiku")


class Offered(TypedDict):
    """A model that can be used. Without `efforts`, nobody said which it offers."""

    model: str
    name: str
    source: str
    efforts: NotRequired[list[str]]


class Left(TypedDict):
    """A model that its tool no longer lists, and when that was first seen."""

    model: str
    name: str
    at: float


class Catalog(TypedDict):
    at: float
    models: list[Offered]
    failed: dict[str, str]
    left: NotRequired[list[Left]]


def _ordered(efforts: Iterable[str]) -> list[str]:
    found = set(efforts)
    return [one for one in EFFORTS if one in found]


def _first_answer(command: Sequence[str], given: str, env: Mapping[str, str] | None) -> dict:
    """The answer Claude Code gives when it starts. It is ended then, so nothing is ever put to a model."""
    with tempfile.TemporaryDirectory() as folder:
        proc = subprocess.Popen(
            command,
            cwd=folder,
            env=env,
            text=True,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        late = threading.Timer(TIMEOUT_SECONDS, proc.kill)
        late.start()
        try:
            assert proc.stdin and proc.stdout
            proc.stdin.write(given + "\n")
            proc.stdin.flush()
            for line in proc.stdout:
                try:
                    said = json.loads(line)
                except ValueError:
                    continue
                if isinstance(said, dict) and said.get("type") == "control_response":
                    return said["response"].get("response") or {}
        finally:
            late.cancel()
            proc.kill()
            with proc:
                pass
    return {}


def from_claude(start: Sequence[str], env: Mapping[str, str] | None = None) -> list[Offered]:
    """An alias such as `opus` is listed as the model it stands for."""
    found: dict[str, Offered] = {}
    for raw in _first_answer([*start, *CLAUDE_FLAGS], json.dumps(ASK_CLAUDE), env).get("models", []):
        model = raw.get("resolvedModel") or raw["value"]
        if model in found or not model.startswith("claude-"):
            continue
        name = raw.get("displayName", "")
        found[model] = Offered(
            model=model,
            name=model if not name or name.startswith("Default") else name,
            source="Claude Code",
            efforts=_ordered(raw.get("supportedEffortLevels", [])),
        )
    return list(found.values())


def from_codex(start: Sequence[str], env: Mapping[str, str] | None = None) -> list[Offered]:
    run = subprocess.run(
        [*start, "debug", "models"],
        capture_output=True,
        text=True,
        timeout=TIMEOUT_SECONDS,
        check=True,
        stdin=subprocess.DEVNULL,
        env=env,
    )
    return [
        Offered(
            model=raw["slug"],
            name=raw.get("display_name") or raw["slug"],
            source="Codex",
            efforts=_ordered(one["effort"] for one in raw.get("supported_reasoning_levels", [])),
        )
        for raw in json.loads(run.stdout)["models"]
        if raw.get("visibility", "list") == "list"
    ]


def from_api(url: str = "https://api.anthropic.com") -> list[Offered]:
    api = Rest(url, KEY, "x-api-key", "", "The Claude API", {"anthropic-version": VERSION})
    found: list[Offered] = []
    params: dict[str, object] = {"limit": 1000}
    while True:
        answer = api.call("GET", "/v1/models", None, **params)
        for raw in answer["data"]:
            if raw.get("lifecycle") == "retired":
                continue
            one = Offered(model=raw["id"], name=raw.get("display_name") or raw["id"], source="the Claude API")
            effort = (raw.get("capabilities") or {}).get("effort")
            if effort:
                one["efforts"] = _ordered(name for name in EFFORTS if (effort.get(name) or {}).get("supported"))
            found.append(one)
        if not answer.get("has_more"):
            return found
        params["after_id"] = answer["last_id"]


def _programs() -> dict[str, tuple]:
    """Who lists each harness's models. A plug-in's takes the place of the kit's."""
    found: dict[str, tuple[str, Callable]] = {"claude": ("Claude Code", from_claude), "codex": ("Codex", from_codex)}
    for name, access in model_access.accesses().items():
        if access.models:
            found[name] = (access.source or name, access.models)
    return found


def _tool(agent: Mapping) -> tuple[list[str], str]:
    start = program(agent.get("first", DEFAULT_AGENT["first"]))
    return start, start[-1].rsplit("/", 1)[-1] if start else ""


def look(agent: Mapping, before: Catalog, now: float, env: Mapping[str, str] | None = None) -> Catalog:
    """Ask each of them. While one can't be asked or lists nothing, no model counts as gone."""
    start, tool = _tool(agent)
    asks = []
    if tool in _programs():
        name, ask = _programs()[tool]
        asks.append((name, lambda: ask(start, env)))
    if os.environ.get(KEY):
        asks.append(("the Claude API", from_api))
    models: dict[str, Offered] = {}
    failed = {}
    for source, asked in asks:
        try:
            found = asked()
            if not found:
                failed[source] = "it listed no models"
        except (ServiceError, NotFound) as e:
            found, failed[source] = [], e.short
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, AttributeError) as e:
            found, failed[source] = [], f"its list couldn't be read ({type(e).__name__})"
        for one in found or [one for one in before["models"] if one["source"] == source]:
            models.setdefault(one["model"], one)
    if failed:
        for one in before["models"]:
            models.setdefault(one["model"], one)
    asked_now = {source for source, _ in asks}
    left = {one["model"]: one for one in before.get("left", [])} | {
        one["model"]: Left(model=one["model"], name=one["name"], at=now)
        for one in before["models"]
        if one["model"] not in models and one["source"] in asked_now
    }
    gone = [one for model, one in left.items() if model not in models]
    return Catalog(at=now, models=list(models.values()), failed=failed, left=gone)


def kept(state_dir: str | Path) -> Catalog:
    try:
        raw = json.loads(catalog_path(state_dir).read_text(encoding="utf-8"))
        models = [one for one in raw["models"] if one["model"]]
        return Catalog(at=float(raw["at"]), models=models, failed=raw["failed"], left=raw.get("left", []))
    except (OSError, ValueError, KeyError, TypeError):
        return Catalog(at=0, models=[], failed={})


def read(state_dir: str | Path) -> Catalog:
    """What was kept, and the models that only the provider's limits name."""
    found = kept(state_dir)
    there = {one["model"] for one in [*found["models"], *found.get("left", [])]}
    more = [
        Offered(model=one["model"], name=one["name"], source=PROVIDER)
        for one in read_limits(state_dir)["models"]
        if one["model"] not in there
    ]
    return Catalog(at=found["at"], models=[*found["models"], *more], failed=found["failed"], left=found.get("left", []))


def efforts(found: Catalog) -> dict[str, list[str]]:
    return {one["model"]: one["efforts"] for one in found["models"] if "efforts" in one}


def _version(model: str) -> list[int]:
    return [int(part) for part in re.findall(r"\d+", model.split("[")[0]) if len(part) < 4]


def suggested(models: Sequence[Offered]) -> list[str]:
    """An order for the ranking, the best first: Claude's by their line, the newest of each. Others stay as listed."""

    def place(one: Offered) -> tuple:
        line = next((at for at, name in enumerate(LINES) if name in one["model"]), None)
        return (1, 0, []) if line is None else (0, line, [-part for part in _version(one["model"])])

    return [one["model"] for one in sorted(models, key=place)]


def _theirs(cfg: Mapping) -> dict[str, str]:
    """What an agent's program is asked with: no environment's keys."""
    found = dict(os.environ)
    env_keys.leave_out(found, cfg)
    return found


def tend(config: str, now: float) -> bool:
    """Look when that is due. Whether it looked."""
    cfg = load_config(config)
    state = cfg["supervisor"]["state_dir"]
    before = kept(state)
    if now - before["at"] < (RETRY_SECONDS if before["failed"] else EVERY_SECONDS):
        return False
    agent = cfg.get("agent", {})
    if not _tool(agent)[1] and not os.environ.get(KEY):
        return False
    _keep(config, state, look(agent, before, now, _theirs(cfg)))
    return True


def _keep(config: str, state: str, found: Catalog) -> None:
    write_atomic(catalog_path(state), json.dumps(found))
    _unrank(config, {one["model"] for one in found.get("left", [])})


def _unrank(config: str, gone: set[str]) -> None:
    """Take what left out of the saved ranking. An agent's run writes no settings, so the next look does it."""
    from factory import knobs
    from factory.setup import Refused

    if os.environ.get(FACTORY_RUN):
        return
    cfg = tomllib.loads(Path(config).read_text(encoding="utf-8"))
    try:
        if "agent.choose.ranking" in knobs.locked_settings(applied(cfg)):
            return
    except Refused:
        return
    ranked = cfg.get("agent", {}).get("choose", {}).get("ranking", [])
    if (still := [one for one in ranked if one not in gone]) != ranked:
        knobs.write(config, {("agent", "choose", "ranking"): still})


def command(config: str) -> str:
    """Look now, and say what was found."""
    cfg = load_config(config)
    state, agent = cfg["supervisor"]["state_dir"], cfg.get("agent", {})
    if not _tool(agent)[1] and not os.environ.get(KEY):
        raise SystemExit(f"[agent] first runs neither claude nor codex, and {KEY} isn't set, so nobody can be asked")
    found = look(agent, kept(state), time.time(), _theirs(cfg))
    _keep(config, state, found)
    wrong = "; ".join(f"{source}: {why}" for source, why in found["failed"].items())
    if not found["models"]:
        raise SystemExit(f"no models were found. {wrong}")
    sources = " and ".join(dict.fromkeys(one["source"] for one in found["models"]))
    return f"Found {len(found['models'])} models from {sources}." + (f" But {wrong}." if wrong else "")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="List the models that can be used here, and their efforts.")
    parser.add_argument("--config", default="factory.toml")
    args = parser.parse_args(argv)
    print(command(args.config))
    for one in read(load_config(args.config)["supervisor"]["state_dir"])["models"]:
        offers = ", ".join(one.get("efforts", [])) or ("no effort levels" if "efforts" in one else "efforts not said")
        print(f"{one['model']}: {offers}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
