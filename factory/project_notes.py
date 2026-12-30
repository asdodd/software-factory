"""What a project's agents are told about it beyond one repo: the notes that learn-project left, and how to use a
repo's own MR template."""

from collections.abc import Collection
from pathlib import Path

from factory.profiles import KIT

TICKETS, REPOS = "TICKETS.md", "REPOS.md"
FOLLOW, ANSWER = "follow", "answer"
WAYS = {FOLLOW: "Follow the Repo's Template", ANSWER: "Use Ours, and Answer Theirs"}


def found(repos: Collection[str], kit: Path = KIT) -> list[Path]:
    """The kit's notes on these repos: those for all of them, for some, and for one. A repo's own lie beside its
    profile."""
    root = kit / "repo_profiles"
    groups = [
        path.name for path in sorted(root.glob("*+*")) if set(path.name.split("+")) & set(repos) and path.is_dir()
    ]
    return [
        path
        for folder in ("shared", *groups, *sorted(repos))
        for name in (REPOS, TICKETS)
        if (path := root / folder / name).is_file()
    ]


def note(repos: Collection[str], kit: Path = KIT) -> str:
    paths = found(repos, kit)
    if not paths:
        return ""
    return (
        f"What was learned about this project is in {', '.join(map(str, paths))}. {REPOS} says how the repos depend on "
        f"each other: read it before you pick repos, plan, or give a merge order. {TICKETS} says how the team uses its "
        "ticket tool: read it before you label, link or draft a ticket. Where a repo shows otherwise, go by the repo, "
        "and correct the note."
    )


def way(cfg: dict) -> str:
    said = cfg.get("code", {}).get("mr_template")
    return said if said in WAYS else FOLLOW


def template_note(cfg: dict) -> str:
    """How to fill in a repo's own MR template, as the person chose in Settings."""
    if way(cfg) == ANSWER:
        return (
            "If a repo has an MR template of its own, the person chose not to copy it. Use the sections that the "
            "profile or the kit's pr skill gives, and answer each question of the repo's template in the section where "
            "it fits. What fits nowhere goes under its own heading at the end. Keep word for word what a CI job or a "
            "bot reads."
        )
    return (
        "If a repo has an MR template of its own, the person chose to follow it: keep its headings, order and "
        "checkboxes, and fill in every one. A section that gates still asks for goes after them."
    )


def about(cfg: dict) -> str:
    """Both, for an agent's first text."""
    repos = cfg.get("scope", {}).get("repos") or cfg.get("code", {}).get("projects") or []
    return "\n".join(part for part in (note(repos), template_note(cfg)) if part)
