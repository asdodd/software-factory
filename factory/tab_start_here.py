"""Start Here: a guide to each repo for someone new, written as a lesson the first time it is asked for."""

from html import escape

from factory import sample_onboarding, teaching
from factory.board_tab import LEARNING, Source, Step, Tab
from factory.config import load_config
from factory.tracker import Scope
from factory.workspaces import source_of

QUESTION = (
    "I'm new to {repo}. Give me a map of it: the main parts and what each does, where to start reading, and how to "
    "install, run and test it on my machine, with the commands the repo itself gives."
)


def _repos(source: Source) -> list[str]:
    root = source.tickets.absolute().parent
    scope = Scope.from_config(load_config(source.config).get("scope"))
    return sorted(repo for repo in scope.repos if source_of(root, repo))


def _table(rows: str) -> str:
    return f"<table><thead><tr><th>Repo</th><th>Guide</th></tr></thead><tbody>{rows}</tbody></table>"


def view(source: Source, now: float) -> str:
    repos = _repos(source)
    if not repos:
        rows = "".join(f"<tr data-row><td>{name}</td><td>Example</td></tr>" for name in sample_onboarding.GUIDES)
        return sample_onboarding.REPOS + _table(rows)
    rows = "".join(
        f"<tr data-row><td>{escape(repo)}</td>"
        f"<td>{teaching.button(source.state, f'guide:{repo}', 'Write Guide', QUESTION.format(repo=repo))}</td></tr>"
        for repo in repos
    )
    return _table(rows)


TAB = Tab(
    group=LEARNING,
    place=68,
    name="start-here",
    title="Start Here",
    icon='<path d="M6 21V4"/><path d="M6 5h12l-3 4 3 4H6"/>',
    view=view,
    script="""
{
  const page = document.querySelector("#start-here");
  page.addEventListener("click", (event) => document.querySelector("#teach").fromElsewhere(event, page));
}
""",
    tour=(
        Step(
            "start-here",
            "Start Here",
            "New to a repo? Write Guide has an agent map it and say how to run and test it. Each guide is a lesson you "
            "can follow up on.",
        ),
    ),
)
