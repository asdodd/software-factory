"""How much of a Claude subscription's 5-hour and weekly limits is left. No model is called for it.

Claude Code gives these numbers to its status line, for Pro and Max accounts, after each answer. As the status
line, this keeps them for the board and shows them. Set it in the kit's project settings, so every clone has it:

    "statusLine": {"type": "command",
                   "command": "cd \"${CLAUDE_PROJECT_DIR:-.}\" && python3 -B -m factory.subscription"}

https://code.claude.com/docs/en/statusline
"""

import json
import sys
import time
from pathlib import Path

from factory.store import Model, ModelLimit, Usage, Window, read_usage, usage_path, write_usage

CONTROL = Path("~/.config/software-factory").expanduser()
NAME = "Claude Subscription"
NO_BALANCE = "Claude Code reports no limits for this subscription"
NO_REPORT = "No limits reported yet. Claude Code reports them once it answers you in a terminal, in a clone of the kit"
STARTED_AGAIN = "Every limit has started again since Claude Code last reported them"
DAMAGED = "The limits Claude Code last reported can't be read"
WINDOWS = {"five_hour": "5-hour limit", "seven_day": "weekly limit", "spend_limit": "spend limit"}


def keep(given: dict, control_dir: str | Path, now: float) -> None:
    """Save exactly what Claude Code said last."""
    write_usage(
        control_dir,
        Usage(
            at=now,
            windows={
                name: Window(
                    used=float(given[name]["used_percentage"]), resets=float(given[name].get("resets_at") or 0)
                )
                for name in WINDOWS
                if name in given
            },
        ),
    )


def _why_none(usage: Usage, control_dir: str | Path) -> str:
    if usage["windows"]:
        return STARTED_AGAIN
    if usage["at"]:
        return NO_BALANCE
    return DAMAGED if any(usage_path(one).exists() for one in (control_dir, CONTROL)) else NO_REPORT


def read(control_dir: str | Path, now: float, on: bool = False) -> list[Model]:
    """The subscription in place of the models, if the settings or Claude Code say there is one.

    The limits are the account's, and the status line keeps them in CONTROL whatever factory it is for. So a factory
    whose settings say subscription, but whose control_dir is another one, shows them too.

    What was said about a window that has started again since no longer holds, so it is left out.
    """
    usage = read_usage(control_dir)
    if on and not usage["at"]:
        usage = read_usage(CONTROL)
    limits = [
        ModelLimit(
            unit=unit,
            per="",
            limit=100,
            left=round(min(max(100 - one["used"], 0), 100)),
            percent=True,
            resets=one["resets"],
        )
        for name, unit in WINDOWS.items()
        if (one := usage["windows"].get(name)) and (not one["resets"] or one["resets"] > now)
    ]
    if not limits:
        there = on or usage["at"]
        note = _why_none(usage, control_dir)
        return [Model(model=NAME, name=NAME, chosen=True, shares=[], limits=[], note=note)] if there else []
    return [Model(model=NAME, name=NAME, chosen=True, shares=[], limits=limits, at=usage["at"])]


def main() -> int:
    """Never fails: an error here would take the person's status line away."""
    now = time.time()
    try:
        raw = json.load(sys.stdin)
        print(raw["model"]["display_name"], end="")
        if raw.get("rate_limits"):
            keep(raw["rate_limits"], CONTROL, now)
        for found in read(CONTROL, now):
            for one in found["limits"]:
                print(f"  {one['unit']} {one['left']}% left", end="")
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        pass
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
