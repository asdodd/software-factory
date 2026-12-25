"""The Settings page: what factory.toml says, in plain words. It changes nothing."""

import tomllib
from html import escape
from pathlib import Path

from factory.agent import DEFAULT_AGENT as AGENT
from factory.board_tab import Source, Tab
from factory.config import DEFAULTS as SUPERVISOR
from factory.services import branch_only

CLAIM = {"pick": "You pick them", "auto": "By itself, the most urgent first"}
MODE = {
    "mine": "Assigned to you",
    "mine+unassigned": "Assigned to you or to nobody",
    "any": "Assigned to anyone",
}

GROUPS: tuple[tuple[str, tuple[tuple[str, str, str, str], ...]], ...] = (
    (
        "How Much at Once",
        (
            ("supervisor.max_tickets", "Claimed tickets", "", "The most the factory holds at a time."),
            ("supervisor.max_agents", "Agents working", "", "The most that work at the same time."),
            ("supervisor.max_per_model", "Agents on one model", "", "0 is no limit of its own."),
        ),
    ),
    (
        "Which Tickets",
        (
            ("supervisor.claim", "Claiming", "", "How a ready ticket gets its agent."),
            ("supervisor.finish_merged", "Finish Merged", "", "End the agent and clean up once every MR is merged."),
            ("scope.mode", "Tickets", "", "Whose ready tickets are listed in Up Next."),
            ("scope.projects", "Projects", "", "Where tickets come from."),
            ("scope.repos", "Repos", "", "The factory works only in these."),
            ("code.branch_only", "Branch Only", "", "Repos that get a branch, and an MR only when you ask."),
        ),
    ),
    (
        "Models",
        (
            ("agent.models.work", "Builds", "", "The model that works on a ticket."),
            ("agent.models.review", "Reviews", "", "The model that reads the finished MR."),
            ("agent.max_reviews", "Reviews of one MR", "", "Another one runs only after a major change."),
        ),
    ),
    (
        "Waiting",
        (
            (
                "agent.quiet_minutes",
                "Hold news for",
                "min",
                "Until nothing more arrives for this long. You aren't held.",
            ),
            ("agent.max_hold_minutes", "Hold news at most", "min", "Then the agent gets it, quiet or not."),
            ("supervisor.poll_minutes", "Full look", "min", "How often everything about a ticket is read again."),
            ("supervisor.conflict_minutes", "Conflicts", "min", "How often MRs are checked for conflicts."),
        ),
    ),
    (
        "When Something Goes Wrong",
        (
            ("agent.wake_timeout_minutes", "Longest run", "min", "A run that takes longer is ended."),
            ("supervisor.max_failures", "Failed runs", "", "After this many in a row it asks you."),
            ("supervisor.max_restarts", "Restarts", "", "After this many of a silent agent it asks you."),
            ("agent.max_auto_wakes", "Runs without you", "", "After this many it stops and asks."),
        ),
    ),
)
SAID = {"supervisor.claim": CLAIM, "scope.mode": MODE}


def _find(cfg: dict, name: str) -> object:
    for part in name.split("."):
        cfg = cfg.get(part, {}) if isinstance(cfg, dict) else {}
    return cfg if cfg != {} else None


def _value(name: str, value: object, unit: str) -> str:
    if value in (None, "", []):
        return "<i>None</i>"
    if isinstance(value, list):
        return "<br>".join(escape(str(one)) for one in value)
    said = SAID.get(name, {}).get(str(value), str(value))
    return escape(f"{said} {unit}".strip())


def _row(cfg: dict, given: dict, setting: tuple[str, str, str, str]) -> str:
    name, title, unit, meaning = setting
    note = "" if _find(given, name) is not None else " <i>(not set)</i>"
    section, _, key = name.rpartition(".")
    return (
        f"<tr data-row><td>{title}</td><td><b>{_value(name, _find(cfg, name), unit)}</b></td><td>{meaning}</td>"
        f"<td><code>[{section}] {key}</code>{note}</td></tr>"
    )


def view(source: Source, now: float) -> str:
    given = tomllib.loads(Path(source.config).read_text())
    cfg = {
        **given,
        "supervisor": {**SUPERVISOR, **given.get("supervisor", {})},
        "agent": {**AGENT, **given.get("agent", {})},
        "scope": {"mode": "mine", **given.get("scope", {})},
        "code": {**given.get("code", {}), "branch_only": sorted(branch_only(given))},
    }
    groups = "".join(
        f"<section><h3>{title}</h3><table><tbody>{''.join(_row(cfg, given, one) for one in settings)}</tbody></table>"
        "</section>"
        for title, settings in GROUPS
    )
    where = f"From <code>{escape(source.config)}</code>. Edit it there, then restart the factory."
    return f'<p class="note">{where}</p>{groups}'


TAB = Tab(
    place=90,
    name="settings",
    title="Settings",
    icon='<path d="M4 7h10M18 7h2M4 17h2M10 17h10"/><circle cx="16" cy="7" r="2"/><circle cx="8" cy="17" r="2"/>',
    view=view,
    style="""
#settings h3 { margin: 18px 0 4px; font-size: 14px; }
#settings section:not(:has(tr:not([hidden]))) { display: none; }
#settings table { width: 100%; table-layout: fixed; }
#settings td { overflow-wrap: anywhere; }
#settings td:nth-child(1) { width: 18%; }
#settings td:nth-child(2) { width: 24%; }
#settings td:nth-child(4) { width: 26%; }
#settings td:nth-child(n+3), #settings .note { color: var(--dim); font-size: 13px; }
#settings code { font: 13px ui-monospace, monospace; }
@media (max-width: 700px) {
  .tab#settings tr { display: grid; grid-template-columns: 1fr 1fr; padding: 6px 0;
    border-bottom: 1px solid var(--line); }
  .tab#settings tr[hidden], #settings td:nth-child(4) { display: none; }
  .tab#settings td { width: auto !important; padding: 2px 0; border: 0; }
  .tab#settings td:nth-child(3) { grid-column: 1 / -1; }
}
#settings i { font-style: normal; color: var(--dim); font-weight: normal; }
""",
)
