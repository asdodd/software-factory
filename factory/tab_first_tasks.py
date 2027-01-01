"""First Tasks: ready tickets small enough for a first change, each with a lesson on the code it touches."""

from html import escape

from factory import sample_onboarding, teaching
from factory.board_tab import LEARNING, Source, Step, Tab
from factory.board_views import link
from factory.store import UpNext, Waiting, read_up_next
from factory.tracker import PRIORITIES

MOST = 10
URGENT = PRIORITIES[:2]
QUESTION = (
    "I'm new and may take ticket {key}, “{title}”, in {repo}. Explain the code it would touch: how it works today, "
    "where the change would go, and how to test it. Don't make the change."
)


def suited(up_next: UpNext) -> list[Waiting]:
    """One repo, nothing in the way and not urgent, the shortest description first."""
    found = (
        t for t in up_next["tickets"] if len(t["repos"]) == 1 and not t["waits_for"] and t["priority"] not in URGENT
    )
    return sorted(found, key=lambda t: (len(t.get("text", "")), t["key"]))[:MOST]


def _table(rows: str) -> str:
    return (
        "<table><thead><tr><th>Ticket</th><th>Title</th><th>Repo</th><th>Priority</th><th>Lesson</th></tr></thead>"
        f"<tbody>{rows}</tbody></table>"
    )


def _row(source: Source, ticket: Waiting) -> str:
    key, title, repo = ticket["key"], ticket["title"], ticket["repos"][0]
    question = QUESTION.format(key=key, title=title, repo=repo)
    return (
        f"<tr data-row><td>{link(key, ticket['url']) if ticket['url'] else escape(key)}</td><td>{escape(title)}</td>"
        f"<td>{escape(repo)}</td><td>{escape(ticket['priority'])}</td>"
        f"<td>{teaching.button(source.state, f'ticket:{key}', 'Explain the Code', question)}</td></tr>"
    )


def view(source: Source, now: float) -> str:
    up_next = read_up_next(source.state)
    tickets = suited(up_next)
    if not tickets:
        rows = "".join(
            f"<tr data-row><td>{key}</td><td>{title}</td><td>{repo}</td><td>{priority}</td><td>Example</td></tr>"
            for key, title, repo, priority in sample_onboarding.FIRST
        )
        return sample_onboarding.TICKETS + _table(rows)
    claiming = (
        "The factory is claiming tickets by itself, so it may take one of these: agree which is yours first."
        if up_next["auto"]
        else "The factory isn't claiming tickets by itself right now."
    )
    return (
        '<p class="note">Ready tickets in one repo, with nothing in the way and not urgent, shortest description '
        f"first. {claiming}</p>"
        + _table("".join(_row(source, ticket) for ticket in tickets))
    )


TAB = Tab(
    group=LEARNING,
    place=69,
    name="first-tasks",
    title="First Tasks",
    icon='<path d="M4 20h4l11-11-4-4L4 16z"/><path d="M13 7l4 4"/>',
    view=view,
    style=".tab#first-tasks .note { color: var(--dim); font-size: 13px; }\n",
    script="""
{
  const page = document.querySelector("#first-tasks");
  page.addEventListener("click", (event) => document.querySelector("#teach").fromElsewhere(event, page));
}
""",
    tour=(
        Step(
            "first-tasks",
            "First Tasks",
            "Ready tickets that suit a first change. Explain the Code teaches you the part a ticket touches before you "
            "start.",
        ),
    ),
)
