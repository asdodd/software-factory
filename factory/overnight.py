"""Claiming by itself for a while: until a time its person picked, `claim = "pick"` acts as "auto"."""

import datetime
import json
import re
import time
from pathlib import Path

from factory.store import write_atomic

TIME = re.compile(r"([01]\d|2[0-3]):([0-5]\d)")


def _path(control: Path) -> Path:
    return control / "claim-until.json"


def until(control: Path) -> float:
    """When it ends, or 0. A file that can't be read claims nothing."""
    try:
        return float(json.loads(_path(control).read_text())["until"])
    except (OSError, ValueError, KeyError, TypeError):
        return 0


def on(control: Path, now: float) -> bool:
    return now < until(control)


def command(control: Path, asked: str, now: float) -> str:
    """`HH:MM` for the next time the clock says that, or `off`."""
    if asked == "off":
        _path(control).unlink(missing_ok=True)
        return "Only you claim tickets again. What is claimed goes on."
    found = TIME.fullmatch(asked)
    if not found:
        raise SystemExit("say a time such as 08:00, or off")
    start = datetime.datetime.fromtimestamp(now)
    end = start.replace(hour=int(found[1]), minute=int(found[2]), second=0, microsecond=0)
    if end <= start:
        end = datetime.datetime.combine(end.date() + datetime.timedelta(days=1), end.time())
    write_atomic(_path(control), json.dumps({"until": end.timestamp()}) + "\n")
    return f"The factory claims by itself until {time.strftime('%A %H:%M', end.timetuple())}."
