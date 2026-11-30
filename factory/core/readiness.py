"""The single shared readiness checklist (factory/skills/readiness.toml),
used by intake and re-checked by workers. Deterministic: no model."""

from __future__ import annotations

import re
import tomllib
from collections.abc import Sequence
from dataclasses import dataclass
from fnmatch import fnmatchcase
from functools import cache
from pathlib import Path

from factory.config.schema import LimitsConfig, RepoRules
from factory.ports.types import Ticket

CHECKLIST = Path(__file__).resolve().parents[1] / "skills" / "readiness.toml"
_ITEM = re.compile(r"^\s*(?:[-*+]|\d+[.)]|\[[ xX]?\])\s+\S")


@dataclass(frozen=True)
class Readiness:
    ready: bool
    failures: tuple[str, ...]


@cache
def checklist() -> tuple[tuple[str, str, str], ...]:
    with CHECKLIST.open("rb") as fh:
        return tuple((c["id"], c["rule"], c["message"]) for c in tomllib.load(fh)["checks"])


def in_scope(repo: str, patterns: Sequence[str]) -> bool:
    """An agent's repos are glob patterns ("data/*", "*"); an empty list means any repo."""
    return not patterns or any(fnmatchcase(repo, p) for p in patterns)


def is_pattern(entry: str) -> bool:
    return any(ch in entry for ch in "*?[")


def text_field(ticket: Ticket, name: str) -> str:
    value = ticket.fields.get(name)
    if isinstance(value, (list, tuple)):
        return "\n".join(f"- {v}" for v in value)
    return str(value or "").strip()


def ticket_repos(ticket: Ticket) -> list[str]:
    """The repos a ticket names in its repo field: one path, or several separated
    by commas, whitespace, or new lines (a list field also works). The first is
    the primary repo. Order is kept; duplicates are dropped."""
    return ticket_repos_text(ticket.fields.get("repo"))


def ticket_repos_text(value: object) -> list[str]:
    items = [str(v) for v in value] if isinstance(value, (list, tuple)) else [str(value or "")]
    out: list[str] = []
    for item in items:
        for part in re.split(r"[,\s]+", item):
            part = part.strip().lstrip("-").strip()
            if part and part not in out:
                out.append(part)
    return out


def acceptance_items(ticket: Ticket) -> list[str]:
    text = text_field(ticket, "acceptance_criteria")
    items = [line for line in text.splitlines() if _ITEM.match(line)]
    return items or ([text] if text else [])


def evaluate(ticket: Ticket, limits: LimitsConfig, repo_scope: Sequence[str] | None = None,
             rules: RepoRules | None = None, has_ci: bool = False, resolve_later: bool = False) -> Readiness:
    """rules=None means the repo has not been cloned yet, so the verify check
    passes provisionally. After the clone, verification is known from the
    ticket's verify steps, factory commands for the repo, or the repo's own CI.
    repo_scope=None skips the scope check. resolve_later=True lets a ticket with
    no repo pass, because the worker infers the repos when it claims it."""
    failures = []
    for _id, rule, message in checklist():
        if rule == "repo_identified":
            repos = ticket_repos(ticket)
            outside = [r for r in repos if repo_scope is not None and not in_scope(r, repo_scope)]
            if not repos and not resolve_later:
                failures.append(message)
            for repo in outside:
                failures.append(f"The repo {repo} is not in this agent's scope.")
        elif rule == "acceptance_criteria_stated":
            if not acceptance_items(ticket):
                failures.append(message)
        elif rule == "verification_known":
            if not text_field(ticket, "verify_steps") and rules is not None and not has_ci and not (
                rules.commands.verify or rules.commands.test
            ):
                failures.append(message)
        elif rule == "scope_bounded":
            size = len(ticket.summary) + len(ticket.description) + len(text_field(ticket, "acceptance_criteria"))
            if size > limits.max_ticket_chars or len(acceptance_items(ticket)) > limits.max_acceptance_criteria:
                failures.append(message)
        else:
            raise ValueError(f"unknown readiness rule {rule!r}")
    return Readiness(not failures, tuple(failures))
