"""Has an agent learn a project's repos with the learn-project skill, when a person asks for it on Getting Started.

A repo has to be set up first, since learning adds to its profile. Several repos can be learned in one ticket, which
is what shows how they use each other. A repo that was learned has a LEARNED.md beside its profile. A ticket on such a
repo refreshes that: it starts from the commit in the file.
"""

from collections.abc import Collection, Iterable, Sequence
from pathlib import Path

from factory import onboard

SKILL = ".claude/skills/learn-project/SKILL.md"
TITLE = "Learn this project: "
AGAIN = "Refresh what was learned: "
TITLE_CHARS = 120


def title(names: Sequence[str], again: bool = False) -> str:
    start = AGAIN if again else TITLE
    said = start + ", ".join(names)
    return said if len(said) <= TITLE_CHARS else f"{start}{names[0]} and {len(names) - 1} more repos"


def learned_by(titles: Iterable[tuple[str, str]]) -> dict[str, str]:
    """The ticket that learns or refreshes each repo, from (title, key) of the open tickets."""
    return {
        name: key
        for said, key in titles
        for start in (TITLE, AGAIN)
        if said.startswith(start)
        for name in said.removeprefix(start).split(" and ")[0].split(", ")
    }


def with_setup() -> str:
    """What a setup ticket also asks for when the person ticks it."""
    return f"""

## Then learn the repo

The person asked for this too. Once the repo is set up, follow `{SKILL}` for it, from its default branch, and put what
it finds into the same MR.

- The profile has what that skill found out, and says how each thing is known.
- Each repo skill it wrote was tried on a past change, and the MR says what came out.
- `{onboard.LEARNED}` beside the profile has the answers and the commit that was looked at.
- What nobody knows yet is in the MR as numbered questions."""


def _again(names: Sequence[str], learned: Collection[str]) -> str:
    """How to go about the repos that were learned before."""
    known = [f"`{name}`" for name in names if name in learned]
    if not known:
        return ""
    return f"""

## Learned before: {", ".join(known)}

Refresh {"these" if len(known) > 1 else "it"} as "Learn again" in that skill says. Start from the commit in
`{onboard.LEARNED}`, look at what changed since, and keep what still holds. Correct or delete what doesn't, and try
each repo skill that a change touches again. The MR says what changed in what is known, or that nothing did."""


def ticket(names: Sequence[str], branch_only: Collection[str], learned: Collection[str] = ()) -> str:
    listed, theirs = ", ".join(f"`{name}`" for name in names), [name for name in names if name in branch_only]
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
changes no code, test, CI file or lint setting of those repos.{into}{_again(names, learned)}

## Acceptance criteria

- Each guide of that skill is answered for each repo, with how it is known: ran, read, asked or open.{
        '''
- `REPOS.md` says once for all of them how the repos use each other, and the order to merge in.'''
        if several
        else ""
    }
- Each repo skill was tried on a past change, and the MR says what came out.
- `TICKETS.md` says how the team uses its ticket tool: its labels and what they mean, its fields, states and links.
- The profile's MR format says how the team writes, labels and assigns its MRs, and what its template asks.
- Code that only this project needs is a plug-in in `plugins/` with a test, and no file of the factory changed for it.
- `{onboard.LEARNED}` beside each profile has the answers and the commit that was looked at.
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
    learned = [one for one in ready if any(branch.learned for branch in repos[one])]
    names = [one for one in ready if one in ([name] if picked is None else picked)]
    theirs = [one for one, branches in repos.items() if branches[0].branch_only]
    return {
        "repo": name,
        "repos": [
            {"name": one, "ready": one in ready, "learned": one in learned}
            for one in sorted(repos, key=lambda one: one != name)
        ],
        "picked": names,
        "again": bool(names) and set(names) <= set(learned),
        "title": title(names, set(names) <= set(learned)) if names else "",
        "text": ticket(names, theirs, learned) if names else "",
    }
