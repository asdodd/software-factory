"""Has an agent learn a project's repos with the learn-project skill, when a person asks for it on Getting Started.

A repo has to be set up first, since learning adds to its profile. Several repos can be learned in one ticket, which
is what shows how they use each other.
"""

from collections.abc import Iterable, Sequence
from pathlib import Path

from factory import onboard

SKILL = ".claude/skills/learn-project/SKILL.md"
TITLE = "Learn this project: "
TITLE_CHARS = 120


def title(names: Sequence[str]) -> str:
    said = TITLE + ", ".join(names)
    return said if len(said) <= TITLE_CHARS else f"{TITLE}{names[0]} and {len(names) - 1} more repos"


def learned_by(titles: Iterable[tuple[str, str]]) -> dict[str, str]:
    """The ticket that learns each repo, from (title, key) of the open tickets."""
    return {
        name: key
        for said, key in titles
        if said.startswith(TITLE)
        for name in said.removeprefix(TITLE).split(" and ")[0].split(", ")
    }


def with_setup() -> str:
    """What a setup ticket also asks for when the person ticks it."""
    return f"""

## Then learn the repo

The person asked for this too. Once the repo is set up, follow `{SKILL}` for it, from its default branch, and put what
it finds into the same MR.

- The profile has what that skill found out, and says how each thing is known.
- Each repo skill it wrote was tried on a past change, and the MR says what came out.
- What nobody knows yet is in the MR as numbered questions."""


def ticket(names: Sequence[str], branch_only: Iterable[str]) -> str:
    listed, theirs = ", ".join(f"`{name}`" for name in names), [name for name in names if name in set(branch_only)]
    several = len(names) > 1
    into = ""
    if theirs:
        into = (
            f" Nothing is written in {', '.join(f'`{name}`' for name in theirs)}, which "
            f"{'are' if len(theirs) > 1 else 'is'} branch-only: what is learned about "
            f"{'them' if len(theirs) > 1 else 'it'} goes into the factory's own repo."
        )
    return f"""Learn how work on {listed} should be done and shown, so that later tickets don't have to work it out
again. Follow `{SKILL}` in the factory's folder.

It writes what it finds into each repo's profile, with small skills beside it where a procedure is worth keeping. It
changes no code, test, CI file or lint setting.{into}

## Acceptance criteria

- Each guide of that skill is answered for each repo, with how it is known: ran, read, asked or open.{
        '''
- How the repos use each other, and the order to merge in, is written down once for all of them.'''
        if several
        else ""
    }
- Each repo skill was tried on a past change, and the MR says what came out.
- What nobody knows yet is in the MR as numbered questions. Nothing is guessed.{
        f'''

Repos: {", ".join(names)}'''
        if several
        else ""
    }"""


def choices(cfg: dict, root: Path, name: str, picked: Sequence[str] | None = None) -> dict:
    """What a person picks a learning ticket's repos from. Only a repo that is set up can be learned."""
    repos: dict[str, list[onboard.Repo]] = {}
    for one in onboard.look(cfg, root):
        repos.setdefault(one.name, []).append(one)
    ready = [one for one, branches in repos.items() if all(branch.ready for branch in branches)]
    names = [one for one in ready if one in ([name] if picked is None else picked)]
    return {
        "repo": name,
        "repos": [{"name": one, "ready": one in ready} for one in sorted(repos, key=lambda one: one != name)],
        "picked": names,
        "title": title(names) if names else "",
        "text": ticket(names, [one for one, branches in repos.items() if branches[0].branch_only]) if names else "",
    }
