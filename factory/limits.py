"""The models we can use and what limits each one, as the provider itself reports it. No model is called.

    python3 -B -m factory.limits --config factory.toml

[limits] by in factory.toml says what we are limited by, and only that is shown:

- "requests" or "tokens", as the provider reports them.
- "subscription", which nobody is asked about (factory/subscription.py).
- "auto", the default: tokens if the provider reports any limit on them, and requests otherwise.

[limits] kind says who to ask. Without it, that is the command if there is one, and otherwise the
Claude API if its key is set:

- "command" runs [limits] command, which prints a JSON list with one entry per model:
  [{"model": "claude-opus-5-5", "limits": [{"unit": "requests", "left": 212, "limit": 300, "per": "hour"}]}].
  A unit is whatever the provider counts: requests, tokens, input tokens. "left" and "per" can be left out, and
  {"model": ..., "left": 212, "limit": 300} is short for one limit on requests. "shares" lists the models that use
  up the same limits. The command should read its token from the environment, because errors show the command.
- "anthropic" asks the Claude API (factory/anthropic.py).

[limits] every_minutes keeps passes from asking more often than that; without it, each pass asks.
[limits.models] picks the models to show on the dashboard: each one's exact ID, as API calls and [agent.models]
use it, and the name the board gives it.
"""

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from factory import model_access, subscription
from factory.anthropic import KEY, Anthropic
from factory.board_views import amount, left_of, reported
from factory.config import load_config
from factory.remote import NotFound
from factory.store import Model, ModelLimit, read_limits
from factory.tracker import ServiceError

TIMEOUT_SECONDS = 30
SUBSCRIPTION = "subscription"
UNITS = {"requests": "request", "tokens": "token"}


def is_subscription(settings: dict) -> bool:
    return settings.get("by") == SUBSCRIPTION


def source(settings: dict) -> str:
    """Who to ask, or "" for nobody."""
    if is_subscription(settings):
        return ""
    if "kind" in settings:
        return "" if settings["kind"] == "command" and not settings.get("command") else settings["kind"]
    if settings.get("command"):
        return "command"
    return "anthropic" if os.environ.get(settings.get("token_env", KEY)) else ""


def now(state_dir: str | Path, control_dir: str | Path, settings: dict, at: float) -> tuple[list[Model], float]:
    """(what limits us, when that was asked): the provider's models or the subscription, never both."""
    asked = read_limits(state_dir)
    if asked["models"] and not is_subscription(settings):
        return asked["models"], asked["at"]
    return subscription.read(control_dir, at, is_subscription(settings)), 0


def _limit(model: str, raw: dict) -> ModelLimit:
    limit, left = float(raw["limit"]), raw.get("left")
    if not limit > 0:
        raise ValueError(f"the limit for {model} is {limit}")
    return ModelLimit(
        unit=raw.get("unit", "requests"),
        per=raw.get("per", ""),
        limit=round(limit),
        left=None if left is None else round(min(max(float(left), 0), limit)),
    )


def _from_command(settings: dict) -> list[Model]:
    run = subprocess.run(
        settings["command"],
        capture_output=True,
        text=True,
        timeout=TIMEOUT_SECONDS,
        check=True,
        stdin=subprocess.DEVNULL,
    )
    return [
        Model(
            model=raw["model"],
            name=raw["model"],
            chosen=False,
            shares=raw.get("shares", []),
            limits=[_limit(raw["model"], one) for one in raw.get("limits", [raw])],
        )
        for raw in json.loads(run.stdout)
    ]


SOURCES = {"command": _from_command, "anthropic": lambda settings: Anthropic(settings).models()}


def _sources() -> dict:
    """Who can be asked: the kit's, and each harness plug-in that reports limits, by its name."""
    added = {name: one.limits for name, one in model_access.accesses().items() if one.limits}
    return {**SOURCES, **added}


def _by(settings: dict, models: list[Model]) -> str:
    by = settings.get("by", "auto")
    if by == "auto":
        return "tokens" if any(UNITS["tokens"] in one["unit"] for m in models for one in m["limits"]) else "requests"
    if by not in UNITS:
        raise ValueError(f"[limits] by is {by}, not one of auto, {', '.join(UNITS)}, {SUBSCRIPTION}")
    return by


def ask(settings: dict) -> list[Model]:
    """Every model the provider reports, with one kind of limit. The chosen ones are first, in the order chosen."""
    kind, names = source(settings), settings.get("models", {})
    sources = _sources()
    if kind not in sources:
        raise ValueError(f"[limits] kind is {kind or 'not set'}, not one of {', '.join(sources)}")
    models = sources[kind](settings)
    unit = UNITS[_by(settings, models)]
    for found in models:
        found["limits"] = [one for one in found["limits"] if unit in one["unit"]]
    given = {found["model"]: found for found in models}
    for model, name in names.items():
        if model not in given:
            raise ValueError(f"the provider reported nothing for {model}")
        given[model]["name"], given[model]["chosen"] = name, True
    return [given[model] for model in [*names, *(model for model in given if model not in names)]]


def _said(one: ModelLimit) -> str:
    if one.get("percent"):
        return left_of(one, one["left"] or 0)
    left = "" if one["left"] is None else f"{amount(one['left'])} left of "
    return f"{left}{amount(one['limit'])} {one['unit']}{one['per'] and ' per ' + one['per']}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Print the models the provider reports, and their limits.")
    parser.add_argument("--config", default="factory.toml")
    path = Path(parser.parse_args(argv).config)
    cfg = load_config(path) if path.exists() else {}
    if not cfg:
        print(f"There is no {path}, so these are the defaults.")
    settings = cfg.get("limits", {})
    if source(settings):
        try:
            found = ask(settings)
        except (ServiceError, NotFound) as e:
            raise SystemExit(f"{e.short} ({e})") from e
        except ValueError as e:
            raise SystemExit(str(e)) from e
    else:
        control = cfg["supervisor"]["control_dir"] if cfg else subscription.CONTROL
        found = subscription.read(control, time.time(), is_subscription(settings))
        if not found:
            raise SystemExit(
                f'nobody to ask: in [limits], set command or by = "{SUBSCRIPTION}", or set {KEY} in the environment'
            )
    for m in found:
        print(
            f"{m['name']}: {', '.join(map(_said, m['limits'])) or m.get('note', 'no limits reported')}"
            + (f" ({reported(m['at'], time.time()).lower()})" if "at" in m else "")
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
