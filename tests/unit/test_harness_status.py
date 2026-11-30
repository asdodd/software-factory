"""Harness results: every harness reads the same status line or result file."""

import json
from datetime import UTC, datetime

from factory.config.schema import FactoryConfig, RepoRules
from factory.core.harness.cli_agents import _status_line
from factory.core.instructions import render
from factory.ports.types import HarnessStatus, Ticket


def test_needs_repos_status_line_carries_the_repos():
    final = 'Need the config repo.\n{"status": "needs_repos", "summary": "config too", "repos": ["platform/cfg"]}'
    result = _status_line(final)
    assert result.status is HarnessStatus.NEEDS_REPOS
    assert result.repos == ("platform/cfg",)
    assert result.summary == "config too"


def test_status_line_without_repos_still_parses():
    result = _status_line(json.dumps({"status": "needs_info", "summary": "?", "questions": ["Which?"]}))
    assert result.status is HarnessStatus.NEEDS_INFO
    assert result.questions == ("Which?",)
    assert result.repos == ()


def test_instructions_explain_needs_repos():
    now = datetime(2026, 1, 1, tzinfo=UTC)
    ticket = Ticket("T-1", "T", "Fix it", "", "Open", "Task", "", frozenset(), frozenset(), None, None, now, now)
    assert "needs_repos" in render(ticket, FactoryConfig(), RepoRules(), [])
