"""What the Monitoring page draws from the looks at the environments: their day, their numbers and what changed."""

import json
from collections.abc import Iterable
from dataclasses import dataclass
from html import escape

from factory.probing import BAD, OK, UNKNOWN, WARN

DAY = 86400
WORDS = {BAD: "Problem", UNKNOWN: "Can't Tell", WARN: "Warning", OK: "OK"}
SIGNS = {BAD: "\u25a0", UNKNOWN: "?", WARN: "\u25b2", OK: "\u25cf"}
ORDER = (BAD, WARN, UNKNOWN, OK)
SERVICES = {
    "web": "Web Addresses",
    "command": "Your Own Checks",
    "aws-alarms": "CloudWatch Alarms",
    "aws-metric": "CloudWatch Metrics",
    "aws-stacks": "CloudFormation",
    "aws-instances": "EC2",
    "aws-services": "ECS",
    "aws-databases": "RDS",
    "aws-buckets": "S3",
}
PARTS = 48
POINTS = 96
WIDE, HIGH = 320, 96
AT_ONCE = 3
MOST_CHANGES = 8
JUST_NOW = "just now"
WINDOWS = {"6": "Last 6 Hours", "24": "Last Day"}
Looks = list[tuple[float, dict[str, list]]]


def service(kind: str) -> str:
    return SERVICES.get(kind, kind)


def worst(statuses: Iterable[str]) -> str:
    found = set(statuses)
    return next((status for status in ORDER if status in found), UNKNOWN)


def how(status: str, more: str = "") -> str:
    return f'<span class="how" data-status="{status}">{SIGNS[status]} {WORDS[status]}{more}</span>'


def long(seconds: float) -> str:
    minutes = max(1, round(seconds / 60))
    if minutes < 90:
        return f"{minutes} min"
    return f"{round(minutes / 60)} h" if minutes < 48 * 60 else f"{round(minutes / 1440)} days"


def age(at: float, now: float) -> str:
    return long(now - at) if round((now - at) / 60) >= 1 else JUST_NOW


def ago(at: float, now: float) -> str:
    said = age(at, now)
    return said if said == JUST_NOW else f"{said} ago"


def _day(environment: str, looks: Looks, now: float) -> str:
    """The last day in PARTS bars. A bar's height and color both say how bad its worst look was."""
    parts: list[set[str]] = [set() for _ in range(PARTS)]
    clean = total = 0
    for at, of in looks:
        mine = [status for name, (status, _) in of.items() if name.startswith(f"{environment}|")]
        place = int(PARTS * (at - now + DAY) / DAY)
        told = [status for status in mine if status != UNKNOWN]
        if mine and 0 <= place <= PARTS:
            parts[min(place, PARTS - 1)].add(worst(told))
            total += bool(told)
            clean += bool(told) and BAD not in told
    bars = "".join(
        f'<i data-status="{worst(one) if one else "none"}" title="{long(DAY - n * DAY / PARTS)} ago: '
        f'{WORDS[worst(one)] if one else "not looked at"}"></i>'
        for n, one in enumerate(parts)
    )
    share = (
        f"{100 * clean // total}% of its last day had no problem" if total else "Nothing could be told in the last day"
    )
    return f'<div class="day" role="img" aria-label="{share}">{bars}</div><p>{share}</p>'


def cards(results: list[dict], looks: Looks, now: float) -> str:
    """One for each environment: how it is, each of its services, and its last day."""
    found = ""
    for environment in dict.fromkeys(one["environment"] for one in results):
        mine = [one for one in results if one["environment"] == environment]
        state = worst(one["status"] for one in mine)
        chips = ""
        for name in dict.fromkeys(service(one["kind"]) for one in mine):
            of = [one for one in mine if service(one["kind"]) == name]
            bad = [one for one in of if one["status"] != OK]
            count = f"{len(bad)} of {len(of)}" if bad else str(len(of))
            status = worst(one["status"] for one in of)
            chips += f'<li data-status="{status}"><span>{SIGNS[status]}</span> {escape(name)} <b>{count}</b></li>'
        found += (
            f'<article data-of="{escape(environment)}" data-status="{state}"><h3>{escape(environment)}{how(state)}</h3>'
            f'<ul class="chips">{chips}</ul>{_day(environment, looks, now)}</article>'
        )
    return f'<div class="cards">{found}</div>'


def _short(value: float) -> str:
    return f"{value:,.0f}" if abs(value) >= 100 else f"{value:g}"


@dataclass(frozen=True)
class Line:
    environment: str
    points: list[tuple[float, float]]


def _thin(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """About POINTS of them: the lowest and highest of each stretch, so that a short peak or drop stays, and the
    newest."""
    if len(points) <= POINTS:
        return points
    size, kept = -(-2 * len(points) // POINTS), {points[-1]}
    for n in range(0, len(points), size):
        stretch = sorted(points[n : n + size], key=lambda one: one[1])
        kept |= {stretch[0], stretch[-1]}
    return sorted(kept)


def _chart(name: str, label: str, lines: list[Line], slots: dict[str, int], limit: float | None, since: float,
           now: float) -> str:  # fmt: skip
    values = [value for line in lines for _, value in line.points]
    low, high = min(values), max(values)
    if limit is not None and limit <= 2 * high:
        high = max(high, limit)
    else:
        limit = None
    low = 0.0 if low < 0.6 * high or low == high else low
    room = (high - low) or 1

    def y(value: float) -> float:
        return HIGH - 3 - (HIGH - 8) * (value - low) / room

    drawn = "".join(
        '<polyline class="s{}" points="{}"/>'.format(
            slots[line.environment],
            " ".join(f"{WIDE * (at - since) / (now - since):.1f},{y(value):.1f}" for at, value in line.points),
        )
        for line in lines
    )
    rule = f'<path class="limit" d="M0 {y(limit):.1f}H{WIDE}"/>' if limit is not None else ""
    data = json.dumps([[line.environment, slots[line.environment], line.points] for line in lines])
    legend = "".join(
        f'<li><i class="s{slots[line.environment]}"></i>{escape(line.environment)} '
        f"<b>{_short(line.points[-1][1])}</b></li>"
        for line in lines
    )
    said = "; ".join(f"{line.environment} {_short(line.points[-1][1])}" for line in lines)
    note = f"<span>Problem above {_short(limit)}</span>" if limit is not None else ""
    return (
        f'<figure data-chart="{escape(data)}" data-since="{since:.0f}" data-until="{now:.0f}">'
        f"<figcaption>{escape(name)}{f' <small>{escape(label)}</small>' if label != name else ''}</figcaption>"
        f'<ul class="legend">{legend}</ul><div class="plot"><span>{_short(high)}</span><span>{_short(low)}</span>'
        f'<svg viewBox="0 0 {WIDE} {HIGH}" preserveAspectRatio="none" role="img" '
        f'aria-label="{escape(f"{name}, {label}. Now: {said}")}">{rule}{drawn}</svg></div>'
        f"<p><span>{long(now - since)} ago</span>{note}<span>now</span></p></figure>"
    )


def charts(results: list[dict], looks: Looks, limits: dict[str, dict[str, float]], now: float) -> str:
    """A chart for each number, with every environment that has it, so that they can be compared. A limit is drawn
    where it is the same for all of them."""
    slots = {name: n % AT_ONCE + 1 for n, name in enumerate(dict.fromkeys(one["environment"] for one in results))}
    environments = list(slots)
    series: dict[tuple[str, str], dict[str, list[tuple[float, float]]]] = {}
    for at, of in looks:
        for name, (_, metrics) in of.items():
            environment, _, thing = name.partition("|")
            for label, value in metrics.items():
                if environment in slots:
                    series.setdefault((thing, label), {}).setdefault(environment, []).append((round(at), value))
    found = ""
    for hours, title in WINDOWS.items():
        since, drawn = now - int(hours) * 3600, ""
        for (thing, label), of_each in series.items():
            for n in range(0, len(environments), AT_ONCE):
                lines = [
                    Line(name, _thin([point for point in of_each.get(name, []) if point[0] >= since]))
                    for name in environments[n : n + AT_ONCE]
                ]
                lines = [line for line in lines if len(line.points) > 2]
                if lines:
                    each = {limits.get(f"{line.environment}|{thing}", {}).get("bad_above") for line in lines}
                    limit = each.pop() if len(each) == 1 else None
                    drawn += _chart(thing.partition("|")[2], label, lines, slots, limit, since, now)
        found += (
            f'<section data-window="{hours}"><h3>Numbers<span>{title}</span></h3>'
            + (f'<div class="charts">{drawn}</div>' if drawn else '<p class="note">They show after a few looks.</p>')
            + "</section>"
        )
    return found


def changes(results: list[dict], looks: Looks, now: float) -> str:
    """What got worse or better in the last day, newest first. A look that couldn't tell is passed over."""
    last: dict[str, tuple[str, float]] = {}
    watched = {(one["environment"], one["check"]) for one in results}
    found = []
    for at, of in looks:
        for name, (status, _) in of.items():
            if status == UNKNOWN or tuple(name.split("|")[:2]) not in watched:
                continue
            before, since = last.get(name, (status, at))
            if before != status:
                found.append((at, name, before, status, at - since))
                since = at
            last[name] = (status, since)
    rows, many = "", 0
    listed: dict[str, int] = {}
    for at, name, before, status, lasted in reversed(found):
        environment, _, thing = name.partition("|")
        listed[environment] = listed.get(environment, 0) + 1
        if listed[environment] > MOST_CHANGES:
            many += 1
            continue
        rows += (
            f'<li data-of="{escape(environment)}"><time>{ago(at, now)}</time>{how(status)}'
            f"<b>{escape(thing.partition('|')[2])}</b> in {escape(environment)}"
            f"<small>was {WORDS[before]}{f' for {long(lasted)}' if before != OK else ''}</small></li>"
        )
    more = f'<p class="note">The {MOST_CHANGES} newest of each environment. {many} more happened.</p>' if many else ""
    return (
        '<section class="changes"><h3>What Changed<span>Last Day</span></h3>'
        + (f"<ul>{rows}</ul>{more}" if found else '<p class="note">Nothing did.</p>')
        + "</section>"
    )
