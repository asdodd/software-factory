"""Every state a ticket shows on the dashboard and on Execute Plan: its words, its color and its column.

A state added to STATES gets all three on both pages.
"""

from html import escape
from typing import NamedTuple

NEEDS, WORKING, REVIEW, IDLE = COLUMNS = ("Needs You", "Working", "Waiting on CI", "Not Running")
OFF = "Not on the Dashboard"
"""Where a plan's ticket is when it has no card."""
ANSWER, MERGE, STUCK, WRAP_UP, CLEAN_UP = "answer", "merge", "stuck", "wrap-up", "clean-up"
NOT_REVIEWED = "not-reviewed"
BUILDING, REVIEWING, YOURS = "building", "reviewing", "yours"
NEXT, RETRY, ASLEEP = "next", "retry", "asleep"
CI_RUNNING, CI_QUEUE, CI_CHECK = "ci-running", "ci-queue", "ci-check"
PEOPLE = "people"
BROKE, HALTED = "broke", "halted"
WAITS, PAUSED, UNLISTED = "waits", "plan-paused", "unlisted"
NOT_MADE, READY, IN_PROGRESS, MERGED, CLOSED = "none", "ready", "working", "merged", "closed"


class State(NamedTuple):
    column: str
    label: str
    color: str
    """The name of a CSS variable of the board's."""


STATES = {
    ANSWER: State(NEEDS, "Needs your answer", "needs"),
    MERGE: State(NEEDS, "Ready to merge", "green"),
    NOT_REVIEWED: State(NEEDS, "Not reviewed again", "failed"),
    STUCK: State(NEEDS, "Something's stuck", "failed"),
    WRAP_UP: State(NEEDS, "For you to wrap up", "blue"),
    YOURS: State(NEEDS, "In your conversation", "teal"),
    CLEAN_UP: State(NEEDS, "Clean up", "purple"),
    BUILDING: State(WORKING, "Agent at work", "blue"),
    REVIEWING: State(WORKING, "Agent reviewing", "purple"),
    CI_RUNNING: State(REVIEW, "CI running", "blue"),
    CI_QUEUE: State(REVIEW, "CI in queue", "needs"),
    CI_CHECK: State(REVIEW, "Checking CI", "dim"),
    BROKE: State(IDLE, "Failed", "failed"),
    HALTED: State(IDLE, "Halted", "purple"),
    NEXT: State(IDLE, "Next in line", "blue"),
    RETRY: State(IDLE, "Trying again later", "needs"),
    PEOPLE: State(IDLE, "With your reviewers", "teal"),
    ASLEEP: State(IDLE, "Asleep", "dim"),
    WAITS: State(IDLE, "Waits for others", "olive"),
    PAUSED: State(IDLE, "Plan paused", "brown"),
    UNLISTED: State(IDLE, "Not in Up Next", "ink"),
    NOT_MADE: State(OFF, "Not Made", "dim"),
    READY: State(OFF, "Ready", "teal"),
    IN_PROGRESS: State(OFF, "In Progress", "blue"),
    MERGED: State(OFF, "Merged", "merged"),
    CLOSED: State(OFF, "Closed Without Merge", "failed"),
}

EMBLEMS = {NEEDS: "!", WORKING: "▶︎", REVIEW: "⧗", IDLE: "‖", OFF: "✓"}
"""A sign for each column, shown beside a state's color."""


def of_column(column: str) -> dict[str, str]:
    """{kind: label} of the states in a column."""
    return {kind: one.label for kind, one in STATES.items() if one.column == column}


def style() -> str:
    """CSS that gives `[data-kind]` its color as --kind, and `.emblem` the picture of the column around it."""
    colors: dict[str, list[str]] = {}
    for kind, one in STATES.items():
        colors.setdefault(one.color, []).append(f"[data-kind={kind}]")
    rules = [f"{', '.join(kinds)} {{ --kind: var(--{color}); }}" for color, kinds in colors.items()]
    for column, sign in EMBLEMS.items():
        rules.append(f'[data-column="{column}"], [data-name="{column}"] {{ --emblem: "{sign}"; }}')
    rules.append(
        ".emblem::before, h2[data-name]::before { content: var(--emblem); display: inline-block; min-width: 12px;"
        " margin-right: 5px; font-weight: 700; text-align: center; }"
    )
    return "\n".join(rules)


def legend() -> str:
    """The columns with their emblems, and under each its states with their colors."""
    groups = []
    for column in (*COLUMNS, OFF):
        spans = "".join(f'<span data-kind="{kind}">{escape(label)}</span>' for kind, label in of_column(column).items())
        name = escape(column)
        groups.append(
            f'<div data-column="{name}"><h4><i class="emblem"></i>{name}</h4><div class="legend">{spans}</div></div>'
        )
    return f'<div class="states">{"".join(groups)}</div>'
