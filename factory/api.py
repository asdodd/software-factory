"""What a plug-in may import. A file in plugins/ takes the factory's names from here and from nowhere else in
factory/, so that the rest can change without breaking it. A name added here stays.

A plug-in that needs one that isn't here is a sign the kit needs it: add it in a change to the kit.
"""

from importlib import import_module
from pathlib import Path

from factory.bitbucket import BitbucketCloudCode, BitbucketCode
from factory.board_tab import (
    DASHBOARD,
    EVERYWHERE,
    FOOT,
    FULL_CONTEXT,
    IN_A_TICKET,
    LEARNING,
    MONITORING,
    OTHER_PAGES,
    PLANNING,
    READ_BUTTONS,
    REPORTS,
    TICKETS,
    UP_NEXT,
    WHOLE_BOARD,
    Extra,
    Keys,
    Rising,
    Source,
    Step,
    Tab,
    Task,
    Things,
    choice,
)
from factory.board_views import link, markdown, talk_html
from factory.config import load_config
from factory.environments import checks as environment_checks
from factory.environments import history as environment_history
from factory.environments import latest as latest_results
from factory.github import GitHubCode, GitHubIssues
from factory.gitlab import GitLabCode, GitLabIssues
from factory.jira import JiraIssues
from factory.model_access import COMMANDS, Access
from factory.monitoring import ORDER, WINDOWS, WORDS, age, ago, how, worst
from factory.probing import (
    BAD,
    NAMES,
    NUMBER,
    OK,
    PAIRS,
    SECONDS,
    TEXT,
    UNKNOWN,
    WARN,
    Check,
    Field,
    KeysRefused,
    Missing,
    Probe,
    Result,
    Unknown,
    declare,
    judge,
)
from factory.remote import (
    PAGE,
    Branches,
    CodeHost,
    Denied,
    Issue,
    Issues,
    NotFound,
    Rejected,
    Rest,
    ask,
    oldest_first,
    one_run,
    patch_lines,
    submodules,
    timestamp,
)
from factory.remote import Result as CIResult
from factory.survey import Seen, Survey
from factory.tracker import (
    CI,
    READY,
    STATUS_PREFIX,
    UNRANKED,
    Branch,
    Budget,
    JobProgress,
    MergeRequest,
    ServiceError,
    Ticket,
    TicketGone,
)


def kit_tab(name: str) -> Tab:
    """The kit's own page of this name, to change a little with dataclasses.replace."""
    for path in sorted(Path(__file__).parent.glob("tab_*.py")):
        tab = import_module(f"factory.{path.stem}").TAB
        if tab.name == name:
            return tab
    raise KeyError(f"The kit has no page named {name}")


__all__ = [
    "Access",
    "BAD",
    "BitbucketCloudCode",
    "BitbucketCode",
    "Branch",
    "Branches",
    "Budget",
    "CI",
    "CIResult",
    "COMMANDS",
    "Check",
    "CodeHost",
    "DASHBOARD",
    "Denied",
    "EVERYWHERE",
    "Extra",
    "FOOT",
    "FULL_CONTEXT",
    "Field",
    "GitHubCode",
    "GitHubIssues",
    "GitLabCode",
    "GitLabIssues",
    "IN_A_TICKET",
    "Issue",
    "Issues",
    "JiraIssues",
    "JobProgress",
    "Keys",
    "KeysRefused",
    "LEARNING",
    "MONITORING",
    "MergeRequest",
    "Missing",
    "NAMES",
    "NUMBER",
    "NotFound",
    "OK",
    "ORDER",
    "OTHER_PAGES",
    "PAGE",
    "PAIRS",
    "PLANNING",
    "Probe",
    "READY",
    "READ_BUTTONS",
    "REPORTS",
    "Rejected",
    "Rest",
    "Result",
    "Rising",
    "SECONDS",
    "STATUS_PREFIX",
    "Seen",
    "ServiceError",
    "Source",
    "Step",
    "Survey",
    "TEXT",
    "TICKETS",
    "Tab",
    "Task",
    "Things",
    "Ticket",
    "TicketGone",
    "UNKNOWN",
    "UNRANKED",
    "UP_NEXT",
    "Unknown",
    "WARN",
    "WHOLE_BOARD",
    "WINDOWS",
    "WORDS",
    "age",
    "ago",
    "ask",
    "choice",
    "declare",
    "environment_checks",
    "environment_history",
    "how",
    "judge",
    "kit_tab",
    "latest_results",
    "link",
    "load_config",
    "markdown",
    "oldest_first",
    "one_run",
    "patch_lines",
    "submodules",
    "talk_html",
    "timestamp",
    "worst",
]
