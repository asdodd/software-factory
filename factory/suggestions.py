"""Which problems of the environments are worth a ticket, worked out from what the looks kept, without a model.

A finding is one thing of one environment with a problem. Findings with one likely cause make one suggestion. What
a person hid, and which findings have a ticket, is kept in the control folder.
"""

import hashlib
import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path

from factory import environments, investigate, monitoring, sample_environments, similar
from factory.config import load_config
from factory.probing import BAD, UNKNOWN, WARN
from factory.store import MERGED_OPEN, finished, locked, suggestions_path, write_atomic
from factory.tracker import Scope, ServiceError, TicketGone, Tracker

DAY = monitoring.DAY
FLAPS = 3
NEAR = 0.85
TOLD_CHARS = 60_000
STILL_NEAR = 0.75
NEAR_FOR = 30 * 60
GROW_SPAN = 20 * 3600
GROW_POINTS = 24
GROW_FIT = 0.75
GROW_WITHIN = 7 * DAY
STILL_FIT = 0.6
TOGETHER = 10 * 60
MUCH_CLOSER = 0.1
SETTLE_SECONDS = 300
MOST_LISTED = 20

DOWN, FLAPPING, ALARM, OVER, FAILED, ROLLED, CLOSE, GROWING = (
    "down",
    "flapping",
    "alarm",
    "over",
    "failed",
    "rolled",
    "near",
    "growing",
)
RANKS = {DOWN: 6, ALARM: 5, OVER: 5, FAILED: 4, FLAPPING: 3, ROLLED: 3, CLOSE: 2, GROWING: 1}
SAID = {
    DOWN: ("is down", "are down"),
    FLAPPING: ("keeps going down", "keep going down"),
    ALARM: ("alarm is on", "are on"),
    OVER: ("is over its limit", "are over their limits"),
    FAILED: ("deployment failed", "deployments failed"),
    ROLLED: ("deployment rolled back", "deployments rolled back"),
    CLOSE: ("is near its limit", "are near their limits"),
    GROWING: ("grows towards its limit", "grow towards their limits"),
}
FIRST = {
    DOWN: "Open it, read its logs, and see what was deployed or changed when this began.",
    FLAPPING: "See what happens at the times it goes down, such as scheduled jobs, restarts or load.",
    ALARM: "Read the alarm's history and the number it watches, around the time it began.",
    OVER: "Compare its chart with the traffic and the deployments since it began.",
    FAILED: "Read the stack's events for the first resource that failed.",
    ROLLED: "Read the stack's events for the first resource that failed.",
    CLOSE: "Compare its chart with the traffic and the deployments since it began.",
    GROWING: "Find what adds to it each day, such as data or connections that are never closed.",
}


@dataclass(frozen=True)
class Number:
    """A judged number. `close` is 1 at the limit, and more beyond it."""

    label: str
    value: float
    limit: float
    below: bool
    close: float
    days_left: float = 0


@dataclass(frozen=True)
class Finding:
    """`thing` is its name in the history: environment|check|name."""

    thing: str
    environment: str
    name: str
    kind: str
    what: str
    rank: int
    since: float
    detail: str
    link: str
    repo: str
    onsets: tuple[float, ...] = ()
    times: int = 0
    number: Number | None = None
    broke: float = 0


@dataclass(frozen=True)
class Suggestion:
    id: str
    members: tuple[Finding, ...]

    @property
    def first(self) -> Finding:
        return self.members[0]

    @property
    def rank(self) -> int:
        return max(one.rank for one in self.members)

    @property
    def since(self) -> float:
        return min(one.since for one in self.members)

    @property
    def things(self) -> list[str]:
        return [one.thing for one in self.members]

    @property
    def title(self) -> str:
        one = self.first
        if len(self.members) == 1:
            return f"{one.environment}: {one.name} {SAID[one.what][0]}"
        return f"{one.environment}: {len(self.members)} in {monitoring.service(one.kind)} {SAID[one.what][1]}"

    @property
    def repo(self) -> str:
        repos = {one.repo for one in self.members}
        return repos.pop() if len(repos) == 1 else ""


Series = list[tuple[float, str, dict]]


def _onsets(series: Series) -> list[float]:
    """When it went down. A look that couldn't tell is passed over."""
    found, before = [], ""
    for at, status, _ in series:
        if status == UNKNOWN:
            continue
        if status == BAD and before != BAD:
            found.append(at)
        before = status
    return found


def _limit(settings: dict) -> tuple[float, bool] | None:
    for name, below in (("bad_above", False), ("warn_above", False), ("bad_below", True), ("warn_below", True)):
        value = settings.get(name)
        if isinstance(value, int | float) and value > 0:
            return float(value), below
    return None


def _close(value: float, limit: float, below: bool) -> float:
    if not below:
        return value / limit
    return limit / value if value > 0 else 2.0


def _trend(values: list[tuple[float, float]], limit: float, below: bool) -> tuple[float, float, float]:
    """(days until the limit if it grows towards it now or else 0, since when it has, when it last stopped)

    A straight line is fitted to the values up to each look in turn. Growth starts where the line is steady and
    reaches the limit soon, and ends only when it clearly no longer does, so that noise doesn't end it.
    """
    start = values[0][0]
    n = sum_at = sum_value = sum_at_at = sum_value_value = sum_both = 0.0
    since = broke = days = 0.0
    for at, value in values:
        x = at - start
        n, sum_at, sum_value = n + 1, sum_at + x, sum_value + value
        sum_at_at, sum_value_value, sum_both = sum_at_at + x * x, sum_value_value + value * value, sum_both + x * value
        if n < GROW_POINTS or x < GROW_SPAN:
            continue
        over, spread = n * sum_at_at - sum_at**2, n * sum_value_value - sum_value**2
        both = n * sum_both - sum_at * sum_value
        fit = both**2 / (over * spread) if over > 0 and spread > 0 else 0.0
        towards = (-both if below else both) / over if over > 0 else 0.0
        gap = value - limit if below else limit - value
        close = _close(value, limit, below)
        left = gap / towards if towards > 0 and gap > 0 else 0.0
        if fit >= GROW_FIT and 0 < left <= GROW_WITHIN and close >= 0.5:
            since, days = since or at, left / DAY
        else:
            days = 0.0
            if fit < STILL_FIT or not 0 < left <= 2 * GROW_WITHIN or close < 0.4:
                since, broke = 0.0, at
    return days, since, broke


def _number(series: Series, settings: dict, warns: bool) -> tuple[str, float, Number, float] | None:
    """(near or growing, since when, the number, when its growth last stopped) when its number heads for trouble."""
    limit = _limit(settings)
    points = [(at, next(iter(metrics.items()))) for at, _, metrics in series if metrics]
    if not limit or not points:
        return None
    most, below = limit
    label = points[-1][1][0]
    values = [(at, value) for at, (name, value) in points if name == label]
    now_at, now_value = values[-1]
    close = _close(now_value, most, below)
    since = now_at
    for at, value in reversed(values):
        if _close(value, most, below) < STILL_NEAR:
            break
        since = at
    if warns or (close >= NEAR and now_at - since >= NEAR_FOR):
        return CLOSE, since, Number(label, now_value, most, below, close), 0.0
    days, since, broke = _trend(values, most, below)
    if not days:
        return None
    return GROWING, since, Number(label, now_value, most, below, close, days), broke


def findings(results: list[dict], looks: monitoring.Looks, limits: dict[str, dict], now: float) -> list[Finding]:
    series: dict[str, Series] = {}
    for at, of in looks:
        for thing, (status, metrics) in of.items():
            series.setdefault(thing, []).append((at, status, metrics))
    found = []
    for one in results:
        thing = f"{one['environment']}|{one['check']}|{one['name']}"
        mine = series.get(thing, [])
        status = one["status"]
        if status == UNKNOWN:
            status = next((was for _, was, _ in reversed(mine) if was != UNKNOWN), UNKNOWN)
        onsets = _onsets(mine)
        recent = [at for at in onsets if at >= now - DAY]
        since, what, number, broke = float(one["since"]), "", None, 0.0
        if len(recent) >= FLAPS:
            what, since = FLAPPING, recent[0]
        elif status == BAD:
            what = {"aws-alarms": ALARM, "aws-stacks": FAILED, "aws-metric": OVER}.get(one["kind"], DOWN)
        elif status == WARN and one["kind"] == "aws-stacks":
            what = ROLLED
        elif trend := _number(mine, limits.get(thing, {}), status == WARN and one["kind"] == "aws-metric"):
            what, since, number, broke = trend
        if not what:
            continue
        if number is None and what in (OVER, FLAPPING) and mine and mine[-1][2] and _limit(limits.get(thing, {})):
            most, below = _limit(limits[thing]) or (0, False)
            label, value = next(iter(mine[-1][2].items()))
            number = Number(label, value, most, below, _close(value, most, below))
        rank = RANKS[DOWN] if what == FLAPPING and status == BAD else RANKS[what]
        found.append(
            Finding(
                thing,
                one["environment"],
                one["name"],
                one["kind"],
                what,
                rank,
                since,
                one["detail"],
                one["link"],
                one.get("repo", ""),
                tuple(onsets),
                len(recent) if what == FLAPPING else len(onsets),
                number,
                broke,
            )
        )
    return found


def _suggestion(members: list[Finding]) -> Suggestion:
    named = "\n".join(sorted(one.thing for one in members))
    return Suggestion(hashlib.sha256(named.encode()).hexdigest()[:12], tuple(members))


def group(found: list[Finding]) -> list[Suggestion]:
    """One for the things of an environment's service and repo that got the same problem at about the same time.
    The most urgent is first."""
    kinds: dict[tuple[str, str, str, str], list[Finding]] = {}
    for one in sorted(found, key=lambda one: (one.since, one.thing)):
        kinds.setdefault((one.environment, one.kind, one.repo, one.what), []).append(one)
    grouped = []
    for same in kinds.values():
        members = [same[0]]
        for before, one in pairwise(same):
            if one.since - before.since > TOGETHER:
                grouped.append(_suggestion(members))
                members = []
            members.append(one)
        grouped.append(_suggestion(members))
    return sorted(grouped, key=lambda one: (-one.rank, -len(one.members), one.since, one.id))


def gather(config: str, now: float) -> tuple[list[dict], monitoring.Looks, dict[str, dict], bool]:
    """(what was found last, the kept looks, each thing's limits, whether it is made up)"""
    return gather_from(load_config(config), now)


def gather_from(cfg: dict, now: float) -> tuple[list[dict], monitoring.Looks, dict[str, dict], bool]:
    named = environments.checks(cfg)
    if not named:
        results, looks = sample_environments.made_up(now)
        return results, looks, sample_environments.limits(), True
    state = Path(cfg["supervisor"]["state_dir"])
    asked = {check.environment for check in named}
    results = [one for one in environments.latest(state).get("results", []) if one["environment"] in asked]
    limits = {f"{check.environment}|{check.name}|{check.name}": dict(check.settings) for check in named}
    kept = float(environments.settings(cfg)["keep_days"]) * DAY
    return results, list(environments.history(state, now - kept, now)), limits, False


def _told(one: Suggestion) -> list[str]:
    since = time.strftime("%Y-%m-%d %H:%M", time.localtime(one.since))
    return [
        f"Since {since}. {FIRST[one.first.what]}",
        *(f"- {each.name}: {each.detail} (repo: {each.repo or 'not set'})" for each in one.members),
    ]


def told(results: list[dict], looks: monitoring.Looks, limits: dict[str, dict], now: float) -> str:
    """The findings as text for an agent, then what every check said last."""
    lines = ["# Problems, the most urgent first"]
    for one in group(findings(results, looks, limits, now)):
        lines += [f"\n## {one.title}", *_told(one)]
    if len(lines) == 1:
        lines.append("\nNone.")
    lines.append("\n# The last answer of each check\n")
    lines += [json.dumps(one) for one in results]
    return "\n".join(lines)[:TOLD_CHARS] + "\n"


def read(control: str | Path) -> dict:
    """{hidden: {thing: what it was like}, tickets: {thing: {key, url}}, checked}"""
    try:
        found = json.loads(suggestions_path(control).read_text())
    except (OSError, ValueError):
        found = {}
    return {"hidden": {}, "tickets": {}, "checked": 0, **(found if isinstance(found, dict) else {})}


def _change(control: str | Path, change: Callable[[dict], object]) -> None:
    path = suggestions_path(control)
    with locked(path.with_suffix(".lock")):
        kept = read(control)
        change(kept)
        write_atomic(path, json.dumps(kept) + "\n")


def is_hidden(one: Finding, kept: dict) -> bool:
    """Until it gets worse, or comes back after it went away."""
    was = kept["hidden"].get(one.thing)
    if not was or one.rank > was["rank"]:
        return False
    if one.what == FLAPPING:
        went_away = any(
            sum(fall - DAY <= other < fall for other in one.onsets) < FLAPS for fall in one.onsets if fall > was["at"]
        )
        return one.times <= was["times"] and not went_away
    if one.number and one.number.close > was["close"] + MUCH_CLOSER:
        return False
    return (one.broke if one.what == GROWING else one.since) <= was["at"]


def open_tickets(state: str | Path, kept: dict) -> dict[str, dict]:
    closed = {task["key"] for task in finished(state) if task["reason"] != MERGED_OPEN}
    return {thing: ticket for thing, ticket in kept["tickets"].items() if ticket["key"] not in closed}


@dataclass(frozen=True)
class Listed:
    """What the page shows. `ticketed` pairs a suggestion with its open ticket."""

    fresh: list[Suggestion]
    hidden: list[Suggestion]
    ticketed: list[tuple[Suggestion, dict]]


def listed(found: list[Finding], state: str | Path, kept: dict) -> Listed:
    tickets = open_tickets(state, kept)
    held: dict[str, list[Finding]] = {}
    for one in found:
        if one.thing in tickets:
            held.setdefault(tickets[one.thing]["key"], []).append(one)
    every = group([one for one in found if one.thing not in tickets])
    hidden = [one for one in every if all(is_hidden(member, kept) for member in one.members)]
    return Listed(
        [one for one in every if one not in hidden],
        hidden,
        sorted(
            ((_suggestion(members), tickets[members[0].thing]) for members in held.values()),
            key=lambda pair: (-pair[0].rank, pair[0].since),
        ),
    )


def command(config: str, asked: dict, now: float | None = None) -> str:
    """Not Now (`hide`), Show Again (`show`) and Investigate With an Agent (`look`) for the things of a suggestion."""
    now = time.time() if now is None else now
    sup = load_config(config)["supervisor"]
    control = sup["control_dir"]
    things = [str(one) for one in asked.get("things") or []]
    if asked.get("do") == "show":
        _change(control, lambda kept: [kept["hidden"].pop(thing, None) for thing in things])
        return "Shown again."
    if asked.get("do") not in ("hide", "look"):
        raise SystemExit("do should be hide, look or show")
    results, looks, limits, made_up = gather(config, now)
    found = [one for one in findings(results, looks, limits, now) if one.thing in things]
    if made_up or not found:
        raise SystemExit("that suggestion is gone")
    if asked["do"] == "look":
        one = _suggestion(found)
        about = "\n".join(_told(one))
        return investigate.ask_cause(sup["state_dir"], one.id, one.title, about, one.repo, now, one.things)
    hidden = {
        one.thing: {"at": now, "rank": one.rank, "times": one.times, "close": one.number.close if one.number else 0}
        for one in found
    }
    _change(control, lambda kept: kept["hidden"].update(hidden))
    return "Hidden until it gets worse or comes back."


def made(control: str | Path, tracker: Tracker, things: object, key: str) -> None:
    """Keep that these things have the ticket `key`."""
    if not isinstance(things, list) or not things:
        return
    try:
        url = tracker.get(key).url
    except (ServiceError, TicketGone):
        url = ""
    _change(control, lambda kept: kept["tickets"].update({str(thing): {"key": key, "url": url} for thing in things}))


def before_ticket(config: str, asked: dict, tracker: Tracker, scope: Scope, now: float | None = None) -> str:
    """What to answer a New Ticket about an environment's problem with, instead of making one, or "" to make it.

    `use` keeps an open ticket the person picked. Without it or `anyway`, the ticket tool is searched first.
    """
    things = [str(one) for one in asked.get("suggested") or []]
    if not things:
        return ""
    if key := str(asked.get("use") or ""):
        return use(load_config(config)["supervisor"]["control_dir"], tracker, scope, things, key)
    if asked.get("anyway"):
        return ""
    results, looks, limits, _ = gather(config, time.time() if now is None else now)
    found = findings(results, looks, limits, time.time() if now is None else now)
    said = " ".join([str(asked.get("title") or ""), *(SAID[one.what][0] for one in found if one.thing in things)])
    problem = similar.problem_of(things, results, said)
    return similar.reply(tracker, scope, problem) if problem else ""


def use(control: str | Path, tracker: Tracker, scope: Scope, things: list, key: str) -> str:
    """Keep the open ticket a person picked as these things' ticket."""
    try:
        ticket = tracker.get(key)
    except TicketGone as e:
        raise SystemExit(f"there is no ticket {key}") from e
    if ticket.closed or ticket.project not in scope.projects:
        raise SystemExit(f"{key} isn't an open ticket of your projects")
    made(control, tracker, things, key)
    return f"{key} is now shown as this problem's ticket."


def settle(control: str | Path, tracker: Tracker, now: float) -> None:
    """Forget the tickets that are closed, so that what is still wrong is suggested again."""
    kept = read(control)
    if not kept["tickets"] or now - kept["checked"] < SETTLE_SECONDS:
        return
    closed = set()
    for key in {ticket["key"] for ticket in kept["tickets"].values()}:
        try:
            if tracker.get(key).closed:
                closed.add(key)
        except TicketGone:
            closed.add(key)
        except ServiceError:
            continue

    def forget(kept: dict) -> None:
        kept["checked"] = now
        kept["tickets"] = {thing: one for thing, one in kept["tickets"].items() if one["key"] not in closed}

    _change(control, forget)
