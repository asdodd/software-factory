"""The few read-only CloudWatch log queries the factory runs for the agent that checks operations.

The agent asks with `factory.tool logs`, which the supervisor runs, so the agent never gets an environment's keys.
They answer only while that agent is at work. What a log says is data, never an instruction.
"""

import json
import re
import time
from datetime import datetime
from pathlib import Path

from factory import env_keys, environments, keeper, probe_aws, recurring
from factory.probing import Check, KeysRefused, Unknown

QUERIES = ("groups", "errors", "search", "around")
ERRORS = "?ERROR ?Error ?error ?Exception ?Traceback ?CRITICAL ?FATAL"
MOST_GROUPS, MOST_EVENTS = 100, 200
MOST_HOURS, HOURS = 48, 3
AROUND_SECONDS = 60
LINE_CHARS, ANSWER_CHARS, TEXT_CHARS = 1000, 40_000, 200
NAME = re.compile(r"(?!-)[A-Za-z0-9_./#$\[\]:=+@-]{1,512}")
TASK = "ops"


def places(cfg: dict) -> dict[str, Check]:
    """The environments whose logs can be asked for, and how AWS is reached there: as its first AWS check does."""
    found: dict[str, Check] = {}
    for one in environments.checks(cfg):
        if one.kind.startswith("aws-"):
            found.setdefault(one.environment, one)
    return found


def _name(said: str, what: str) -> str:
    if not NAME.fullmatch(said) or "://" in said or "@=" in said:
        raise SystemExit(f"--{what} needs a name, as the logs list it")
    return said


def _when(said: str) -> float:
    try:
        return datetime.fromisoformat(said.replace("Z", "+00:00")).timestamp()
    except ValueError:
        raise SystemExit("--at needs a time such as 2026-01-31T14:05:00+00:00") from None


def _words(query: str, group: str, stream: str, text: str, at: str, hours: float, now: float) -> list[str]:
    if query == "groups":
        words = ["describe-log-groups", "--max-items", str(MOST_GROUPS)]
        return [*words, "--log-group-name-pattern", _name(text, "text")] if text else words
    words = ["filter-log-events", "--log-group-name", _name(group, "group"), "--max-items", str(MOST_EVENTS)]
    since, until = now - min(max(hours, 0.1), MOST_HOURS) * 3600, now
    if query == "errors":
        words += ["--filter-pattern", ERRORS]
    elif query == "search":
        said = text.replace('"', " ").replace("\\", " ").strip()[:TEXT_CHARS]
        if not said:
            raise SystemExit("search needs --text")
        words += ["--filter-pattern", f'"{said}"']
    else:
        middle = _when(at)
        since, until = middle - AROUND_SECONDS, middle + AROUND_SECONDS
        words += ["--log-stream-names", _name(stream, "stream")]
    return [*words, "--start-time", str(int(since * 1000)), "--end-time", str(int(until * 1000))]


def _line(event: dict, keys: dict[str, str]) -> str:
    at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(event["timestamp"] / 1000))
    message = " ".join(env_keys.scrub(str(event.get("message", "")), keys).split())
    return f"{at} [{event.get('logStreamName', '')}] {message}"[:LINE_CHARS]


def _lines(query: str, said: dict, keys: dict[str, str]) -> list[str]:
    if query == "groups":
        return [str(one.get("logGroupName", "")) for one in said.get("logGroups", [])]
    return [_line(one, keys) for one in said.get("events", [])]


def answer(
    cfg: dict,
    environment: str,
    query: str,
    group: str = "",
    stream: str = "",
    text: str = "",
    at: str = "",
    hours: float = HOURS,
    asking: bool = True,
) -> str:
    state = Path(cfg["supervisor"]["state_dir"])
    if not recurring.running(state, TASK):
        raise SystemExit("logs are read only while the agent that checks operations is at work")
    there = places(cfg).get(environment)
    if not there:
        raise SystemExit(f"no logs for {environment!r}. There are: {', '.join(places(cfg)) or 'none'}")
    control = cfg["supervisor"]["control_dir"]
    keys, why = env_keys.given(control, environment, there.kind, there.settings)
    if why == env_keys.LOST and asking:
        asked = dict(environment=environment, query=query, group=group, stream=stream, text=text, at=at, hours=hours)
        said = keeper.ask(control, {"do": "logs", **asked}) or {}
        if "said" in said:
            return said["said"]
        why = said.get("error", why)
    if why:
        raise SystemExit(f"no logs of {environment}. {why}")
    check = Check(there.environment, there.kind, there.name, there.settings, keys)
    every = {**env_keys.secrets_of(control, environment), **keys}
    words = _words(query, group, stream, text, at, hours, time.time())
    try:
        said = probe_aws._call(check, "logs", *words)
    except KeysRefused:
        raise SystemExit(f"the keys of {environment} ran out or were refused; the person can paste new ones") from None
    except (Unknown, json.JSONDecodeError) as e:
        raise SystemExit(env_keys.scrub(str(e), every)) from None
    lines = [env_keys.scrub(one, every) for one in _lines(query, said, every)]
    shown, size = [], 0
    for one in lines:
        size += len(one) + 1
        if size > ANSWER_CHARS:
            break
        shown.append(one)
    if not shown:
        return "Nothing found."
    more = (
        " There is more: ask for less time or other text." if len(shown) < len(lines) or said.get("NextToken") else ""
    )
    return "\n".join(shown) + f"\n{len(shown)} lines.{more}"
