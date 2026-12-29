"""Open tickets about the same problem of an environment, looked for before a ticket is made of it.

Likeness is worked out without a model: a ticket has to name the thing and say something that is wrong with it, or
name the environment and use the error's own words. The ticket tool is only asked for tickets that hold one of a
few of these words, and they are judged here.
"""

import json
import re
from dataclasses import dataclass

from factory.tracker import Scope, ServiceError, Ticket, TicketGone, Tracker

SIMILAR = "SIMILAR "
"""A reply that starts with this made nothing: the person picks one of its tickets, or makes a new one anyway."""
MOST_SHOWN = 5
MOST_WORDS = 3
READ_CHARS = 8_000

SAID_AS = {
    "down": (
        "down unreachable unavailable offline outage dead crash crashed crashing stopped refused refuses 502 503 504"
    ),
    "error": "error fail failed failing failure exception broken 500 5xx alarm",
    "limit": "limit high maxed full exceed exceeded spike saturated pegged above",
    "slow": "slow slower slowly latency timeout hang hanging lag",
    "deploy": "deploy deployed deployment rollback stack release cloudformation",
    "expired": "expire expired expiry old stale outdated",
    "cpu": "cpu processor load cpuutilization",
    "memory": "memory ram heap oom",
    "disk": "disk storage volume filesystem drive space",
    "database": "database db rds postgres mysql",
    "certificate": "certificate cert tls ssl",
    "production": "prod production live",
}
TROUBLES = frozenset(("down", "error", "limit", "slow", "deploy", "expired"))
PHRASES = (
    (r"not (?:responding|answering|reachable)|no (?:answer|response)|won'?t (?:load|open|start)", " down "),
    (r"timed? out|times out|timing out", " timeout "),
    (r"running (?:out|hot)|ran out|maxed out|too (?:high|much|many|full)|over (?:its|the) limit", " limit "),
    (r"rolled back", " rollback "),
)
COMMON = frozenset(
    re.findall(
        r"\w+",
        "about after again alarm also average been before check checks days environment from have health "
        "hours into its last look metric minutes more not number only page seconds server service shows "
        "since than that the their them then there these this value was were when where which while will "
        "with within ",
    )
)


def _stem(word: str) -> str:
    return word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word


CONCEPTS = {_stem(word): concept for concept, words in SAID_AS.items() for word in words.split()}


def _words(text: str) -> list[str]:
    text = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", text).lower()
    for pattern, means in PHRASES:
        text = re.sub(rf"\b(?:{pattern})\b", means, text)
    return re.findall(r"[a-z0-9]+", text)


def _meant(word: str) -> str:
    stem = _stem(word)
    return CONCEPTS.get(stem, stem)


def _concepts(text: str) -> set[str]:
    return {_meant(word) for word in _words(text)}


def _distinct(word: str) -> bool:
    stem = _stem(word)
    return len(stem) > 3 and not word.isdecimal() and word not in COMMON and stem not in CONCEPTS


@dataclass(frozen=True)
class Problem:
    environments: tuple[str, ...]
    names: tuple[str, ...]
    error: str
    """What the check said, and what else was said about it."""


def problem_of(things: list[str], results: list[dict], said: str = "") -> Problem | None:
    """`things` are names in the history: environment|check|name. One that no check names any more keeps its names."""
    parts = [thing.split("|", 2) for thing in things]
    parts = [one for one in parts if len(one) == 3]
    if not parts:
        return None
    by_thing = {f"{one['environment']}|{one['check']}|{one['name']}": one for one in results}
    errors = [str(by_thing[thing].get("detail", "")) for thing in things if thing in by_thing]
    return Problem(
        tuple(dict.fromkeys(one[0] for one in parts)),
        tuple(dict.fromkeys(one[2] for one in parts)),
        " ".join([*errors, said]),
    )


def named_in(text: str, results: list[dict]) -> list[str]:
    """The things that a suggestion is about: it names them, and their environment or that something is wrong."""
    words, meant = set(_words(text)), _concepts(text)
    found = []
    for one in results:
        name = _concepts(one["name"])
        here = set(_words(one["environment"])) <= words
        specific = len(set(_words(one["name"]))) > 1
        if name and name <= meant and (here or (one["status"] != "ok" and (specific or (meant - name) & TROUBLES))):
            found.append(f"{one['environment']}|{one['check']}|{one['name']}")
    return found


def likeness(problem: Problem, text: str) -> int:
    """How alike a ticket's text is to the problem, or 0 when it isn't about it."""
    text = text[:READ_CHARS]
    words, meant = set(_words(text)), _concepts(text)
    names = [_concepts(name) for name in problem.names]
    named = [name for name in names if name and name <= meant]
    in_names = set().union(*named) if named else set()
    here = any({_meant(w) for w in _words(one)} <= meant for one in problem.environments)
    troubles = (meant & _concepts(problem.error) & TROUBLES) - in_names
    own = {_stem(w) for w in _words(problem.error) if _distinct(w)} - set().union(*names, set())
    shared = len(own & {_stem(w) for w in words})
    if named:
        telling = bool(in_names - TROUBLES - COMMON)
        said_by_name = bool(in_names & TROUBLES) and telling and here
        alike = shared >= 2 or said_by_name or (bool(troubles) and (telling or here))
    else:
        alike = here and shared >= 2 and bool(troubles)
    return 4 * bool(named) + 2 * len(troubles) + 2 * here + min(shared, 3) if alike else 0


def search_words(problem: Problem) -> list[str]:
    """The words the ticket tool is asked for: those of the names, then the error's own."""
    named = [w for name in problem.names for w in _words(name) if len(w) > 2 and w not in COMMON and not w.isdecimal()]
    said = [w for w in _words(problem.error) if _distinct(w)]
    return list(dict.fromkeys([*named, *said]))[:MOST_WORDS]


def find(tracker: Tracker, scope: Scope, problem: Problem) -> list[Ticket]:
    """The open tickets that look alike, the likest first."""
    words = search_words(problem)
    if not words:
        return []
    scored = [(likeness(problem, one.text), one) for one in tracker.search(sorted(scope.projects), words)]
    return [one for score, one in sorted(scored, key=lambda pair: -pair[0]) if score][:MOST_SHOWN]


def reply(tracker: Tracker, scope: Scope, problem: Problem) -> str:
    """What to say instead of making the ticket, or "" to go on and make it."""
    try:
        found = find(tracker, scope, problem)
    except ServiceError as e:
        return SIMILAR + json.dumps({"failed": str(e), "tickets": []})
    if not found:
        return ""
    listed = [{"key": t.key, "title": t.title, "status": t.status, "url": t.url} for t in found]
    return SIMILAR + json.dumps({"tickets": listed})


def open_ticket(tracker: Tracker, scope: Scope, key: str) -> Ticket:
    """The ticket a person picked, which has to be an open one of their projects."""
    try:
        ticket = tracker.get(key)
    except TicketGone as e:
        raise SystemExit(f"there is no ticket {key}") from e
    if ticket.closed or ticket.project not in scope.projects:
        raise SystemExit(f"{key} isn't an open ticket of your projects")
    return ticket
