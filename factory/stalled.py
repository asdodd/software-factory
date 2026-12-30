"""Whether a ticket may be stuck: nothing has happened to it for longer than its state should take.

The rest of the factory finds what is broken: a silent runner, runs that fail, CI that takes too long. This is for a
ticket on which nothing failed and nothing moves. It reads local files only.
"""

from factory import states
from factory.board_views import age

SLOWER = 4
"""How much longer it may take where less can be seen: an agent whose log can't be read, or CI's queue."""
DAYS = 24
"""How much longer it may take where a person decides: a day, when the setting is an hour."""

AGENT = (states.BUILDING, states.REVIEWING)
YOURS = (states.ANSWER, states.MERGE, states.NOT_REVIEWED, states.STUCK, states.WRAP_UP, states.BROKE)
SAID = {
    states.ASLEEP: "Nothing has happened for {}, and nothing is set to wake its agent. Message it to go on",
    states.CI_CHECK: "Its CI couldn't be read for {}. Look at Factory Issues, or at the MR",
    states.CI_QUEUE: "It has been in CI's queue for {}. Check that a runner is free",
    states.PEOPLE: "It has been with your reviewers for {}",
    states.YOURS: "Nothing has happened in your conversation for {}",
}


def why(kind: str, quiet: float, limit: float, seen: bool, moves: bool) -> str:
    """What to say of a ticket on which nothing happened for `quiet` seconds, or nothing while that is normal.

    `seen` says whether its agent's log can be read, and `moves` whether a waiting ticket should have gone on:
    there is something for its agent to do, and no other agent is at work.
    """
    if not limit:
        return ""
    spent = age(quiet)
    if kind in AGENT:
        if quiet < limit * (1 if seen else SLOWER):
            return ""
        does = "Its agent has written nothing" if seen else "Its agent has been at work"
        return f"May be stuck. {does} for {spent}. Open it to look, or halt it"
    if kind == states.NEXT:
        if quiet < limit * (1 if moves else DAYS):
            return ""
        return f"May be stuck. It has waited {spent} for its turn" + (", and no agent is at work" if moves else "")
    if kind in (states.ASLEEP, states.CI_CHECK, states.CI_QUEUE):
        slow = SLOWER if kind == states.CI_QUEUE else 1
        return f"May be stuck. {SAID[kind].format(spent)}" if quiet >= limit * slow else ""
    if quiet < limit * DAYS:
        return ""
    if kind in YOURS:
        return f"It has waited {spent} for you"
    return SAID[kind].format(spent) if kind in SAID else ""
