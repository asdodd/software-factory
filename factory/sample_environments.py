"""Made-up environments for the Monitoring pages while none is set up: how they are now, and their last day."""

import math
from dataclasses import dataclass, field

from factory.probing import BAD, OK, WARN

STEP = 600
DAY = 86400
Look = tuple[float, dict[str, list]]


@dataclass(frozen=True)
class Trouble:
    """From `began` to `ended` minutes ago. Its numbers are `times` what they usually are."""

    began: int
    ended: int
    status: str
    detail: str
    times: float = 1


@dataclass(frozen=True)
class Thing:
    """`usual` holds each number's middle and how far it moves around it."""

    kind: str
    check: str
    name: str
    detail: str
    usual: dict[str, tuple[float, float]] = field(default_factory=dict)
    trouble: tuple[Trouble, ...] = ()
    limits: dict[str, float] = field(default_factory=dict)


def _things(live: bool) -> tuple[Thing, ...]:
    busy = 1.0 if live else 0.35
    slow = Trouble(38, 0, BAD, "Threshold crossed: 3 datapoints over 25 errors a minute", 12)
    blip = Trouble(760, 725, WARN, "Slower than 400 ms", 2.6)
    full = Trouble(410, 330, WARN, "Over 70% for 10 minutes", 1.25)
    rolled = "UPDATE_ROLLBACK_COMPLETE The following resource(s) failed to update: [SearchIndex]."
    return (
        Thing(
            "web",
            "Portal answers",
            "Portal answers",
            "Answered 200",
            {"Answer ms": (180 * (2 - busy), 30)},
            (blip,) if live else (),
        ),
        Thing("web", "Sign-in answers", "Sign-in answers", "Answered 200", {"Answer ms": (95 if live else 130, 18)}),
        Thing(
            "aws-metric",
            "Portal CPU",
            "Portal CPU",
            "",
            {"CPUUtilization %": (55 * busy + 5, 8)},
            (full,) if live else (),
            {"warn_above": 70, "bad_above": 90},
        ),
        Thing(
            "aws-metric",
            "Requests",
            "Requests a minute",
            "",
            {"RequestCount": (2400 * busy, 900 * busy)},
        ),
        Thing(
            "aws-metric",
            "Errors",
            "Errors a minute",
            "",
            {"HTTPCode_5XX": (4 * busy, 1.5 * busy)},
            (slow,) if live else (),
            {"warn_above": 10, "bad_above": 25},
        ),
        Thing(
            "aws-metric",
            "Queue",
            "Billing queue",
            "",
            {"Messages waiting": (40 * busy, 25 * busy)},
        ),
        Thing("aws-alarms", "Alarms", "portal-5xx-errors", "Under its threshold", {}, (slow,) if live else ()),
        Thing("aws-alarms", "Alarms", "billing-queue-age", "Under its threshold"),
        Thing("aws-alarms", "Alarms", "database-connections", "Under its threshold"),
        Thing("aws-stacks", "Stacks", "portal", "UPDATE_COMPLETE"),
        Thing(
            "aws-stacks",
            "Stacks",
            "search",
            "UPDATE_COMPLETE",
            {},
            () if live else (Trouble(190, 0, WARN, rolled),),
        ),
        Thing("aws-stacks", "Stacks", "billing", "UPDATE_COMPLETE"),
        Thing("aws-instances", "Machines", "portal-web-1", "running"),
        Thing("aws-instances", "Machines", "portal-web-2", "running"),
        Thing(
            "aws-instances",
            "Machines",
            "nightly-jobs",
            "running",
            {},
            () if live else (Trouble(540, 505, BAD, "stopped, not running"),),
        ),
        Thing("aws-services", "Services", "billing-api", "4 of 4 tasks run", {"Tasks running": (4, 0)}),
        Thing("aws-databases", "Databases", "portal-main", "available"),
        Thing("aws-buckets", "Backups", "portal-backups", "backups/portal.dump is 5 hours old"),
    )


ENVIRONMENTS = {"Test": _things(live=False), "Live": _things(live=True)}


def curve(middle: float, swing: float, at: float, seed: int = 0) -> float:
    """A number over a day: busiest in the afternoon, with some unrest that is the same each time it is asked."""
    day = math.sin(2 * math.pi * (at / DAY - 0.6))
    unrest = math.sin(at / 1700 + seed) * 0.5 + math.sin(at / 530 + 2 * seed) * 0.3
    return max(0.0, middle + swing * (day + unrest) / 1.4)


def _at(thing: Thing, seed: int, at: float, now: float) -> tuple[str, str, dict[str, float]]:
    ago = (now - at) / 60
    found = next((one for one in thing.trouble if one.ended <= ago <= one.began), None)
    times = found.times if found else 1
    metrics = {name: round(curve(*usual, at, seed) * times, 1) for name, usual in thing.usual.items()}
    return (found.status, found.detail, metrics) if found else (OK, thing.detail, metrics)


def made_up(now: float) -> tuple[list[dict], list[Look]]:
    """(what a look finds now, the looks of the last day), in the shape factory.environments keeps them."""
    now -= now % STEP
    results: list[dict] = []
    looks: dict[float, dict[str, list]] = {now - n * STEP: {} for n in reversed(range(DAY // STEP))}
    for environment, things in ENVIRONMENTS.items():
        for seed, thing in enumerate(things, len(environment)):
            for at, of in looks.items():
                status, _, metrics = _at(thing, seed, at, now)
                of[f"{environment}|{thing.check}|{thing.name}"] = [status, metrics]
            status, detail, metrics = _at(thing, seed, now, now)
            changed = min((60 * (one.ended or one.began) for one in thing.trouble), default=9 * DAY)
            results.append({
                "environment": environment,
                "check": thing.check,
                "kind": thing.kind,
                "name": thing.name,
                "status": status,
                "detail": detail,
                "link": "",
                "metrics": metrics,
                "since": now - changed,
                "repo": "",
            })
    return results, list(looks.items())


def limits() -> dict[str, dict[str, float]]:
    return {f"{of}|{thing.check}|{thing.name}": thing.limits for of, things in ENVIRONMENTS.items() for thing in things}
