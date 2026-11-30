"""Value types shared by the worker and the stages of one run."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from factory.config.schema import RepoRules
from factory.core import gates, workspace
from factory.ports.types import CheckoutResult, Command, CommandResult, Outcome, RepoRef, Workspace


@dataclass
class RunReport:
    ticket_key: str
    outcome: Outcome
    detail: str = ""
    run_id: str = ""
    mr_url: str = ""
    branch: str = ""


@dataclass
class SandboxRuntime:
    """Runs commands in one directory of the workspace. env is added to every
    command and wins over the command's own (the harness cannot unset it)."""

    sandbox: object
    workspace: Workspace
    subdir: str
    env: Mapping[str, str] = field(default_factory=dict)

    def run(self, command: Command) -> CommandResult:
        cwd = self.subdir if command.cwd in ("", ".") else f"{self.subdir}/{command.cwd}"
        return self.sandbox.run(self.workspace, Command(command.argv, cwd, {**command.env, **self.env},
                                                         command.timeout_seconds, command.stdin_path))


@dataclass
class FixRequest:
    """Work on the agent's own MR branch: a reviewer change request, or /apply."""

    repo: str
    mr_id: str
    branch: str
    thread_id: str
    request: str
    comment_id: str
    apply: list[dict] = field(default_factory=list)
    record: str = ""  # the MR record key, when it is not the ticket key (multi-repo tickets)


@dataclass
class RepoWork:
    """One repo of a run: its clone, its rules, and its isolated copy.

    dir is the repo's directory in a multi-repo workspace ("" with one repo,
    where the copy is the harness's working directory itself)."""

    ref: RepoRef
    dir: str
    clone_root: Path
    checkout: CheckoutResult
    rules: RepoRules
    copy: Path | None = None
    found: list = field(default_factory=list)
    stats: workspace.LineStats | None = None

    @property
    def subdir(self) -> str:
        return f"work/{self.dir}" if self.dir else "work"

    def shown(self, path: str) -> str:
        return f"{self.dir}/{path}" if self.dir else path


class Stop(Exception):
    def __init__(self, outcome: Outcome, detail: str) -> None:
        super().__init__(detail)
        self.outcome = outcome
        self.detail = detail


class GaveUp(Exception):
    pass


def prefixed(report: gates.GateReport, repo: str) -> gates.GateReport:
    if not repo:
        return report
    return gates.GateReport([f"{repo}: {f}" for f in report.failures], [f"{repo}: {f}" for f in report.flags])
