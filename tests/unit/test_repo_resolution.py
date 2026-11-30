from datetime import UTC, datetime, timedelta

from factory.adapters.fake.clock import FakeClock
from factory.config.schema import LimitsConfig, RepoSetsConfig
from factory.core import readiness
from factory.core.repo_resolution import MAX_PROMPT_CANDIDATES, RepoResolver, mentioned, repo_set, shortlist_for
from factory.ports.types import Ticket

T0 = datetime(2026, 1, 5, tzinfo=UTC)


class Host:
    def __init__(self, repos, fail=False):
        self.repos = repos
        self.fail = fail
        self.calls = 0

    def list_repos(self):
        self.calls += 1
        if self.fail:
            raise RuntimeError("host down")
        return list(self.repos)


def ticket(**fields):
    return Ticket("SIM-1", "SIM", "s", "d", "Open", "Task", "Medium", frozenset(), frozenset(), None, None, T0, T0,
                  fields)


def test_scope_patterns_and_empty_scope():
    assert readiness.in_scope("data/ingest", ["data/*"])
    assert readiness.in_scope("data/sub/ingest", ["data/*"])
    assert not readiness.in_scope("qa/output-quality", ["data/*"])
    assert readiness.in_scope("anything/at-all", [])
    assert readiness.in_scope("web/portal", ["web/portal"]) and not readiness.in_scope("web/portal2", ["web/portal"])


def test_readiness_allows_missing_repo_only_when_resolving_later():
    t = ticket(acceptance_criteria="- works")
    assert not readiness.evaluate(t, LimitsConfig(), ["data/*"]).ready
    assert readiness.evaluate(t, LimitsConfig(), ["data/*"], resolve_later=True).ready
    out = readiness.evaluate(ticket(repo="qa/x", acceptance_criteria="- works"), LimitsConfig(), ["data/*"],
                             resolve_later=True)
    assert out.failures == ("The repo qa/x is not in this agent's scope.",)


def test_mentions_keep_order_and_respect_name_boundaries():
    c = ["data/ingest", "data/ingest-v2", "qa/output-quality", "group/data/ingest"]
    assert mentioned("qa/output-quality, then https://gl/data/ingest/-/merge_requests/3.", c) == [
        "qa/output-quality", "data/ingest"]
    assert mentioned("only data/ingest-v2 here", c) == ["data/ingest-v2"]
    assert mentioned("git@gl:group/data/ingest.git", c) == ["group/data/ingest"]
    assert mentioned("see data/ingest/src/reader.py", c) == ["data/ingest"]
    assert mentioned("nothing relevant, and/or src/calc.py", c) == []


def test_candidates_from_explicit_list_skip_the_host():
    host = Host(["a/one"])
    r = RepoResolver(host, FakeClock(T0))
    assert r.candidates(["web/portal", "web/app"]) == ["web/portal", "web/app"]
    assert host.calls == 0


def test_candidates_from_patterns_use_a_cached_host_list():
    host = Host(["data/ingest", "data/export", "qa/output-quality", "web/portal"])
    clock = FakeClock(T0)
    r = RepoResolver(host, clock)
    assert r.candidates(["data/*", "qa/output-quality"]) == ["qa/output-quality", "data/ingest", "data/export"]
    assert r.candidates([]) == host.repos
    assert host.calls == 1
    clock.advance(minutes=11)
    r.candidates([])
    assert host.calls == 2


def test_resolve_order_named_then_single_then_model():
    host = Host(["data/ingest", "qa/output-quality"])
    r = RepoResolver(host, FakeClock(T0))
    named = r.resolve("touches qa/output-quality and data/ingest", [], ask=None)
    assert named.repos == ("qa/output-quality", "data/ingest") and named.how == "named in the ticket"
    single = r.resolve("whatever", ["data/ingest"], ask=None)
    assert single.repos == ("data/ingest",) and single.how == "the only repo in scope"
    asked = r.resolve("ingest is slow", [], ask=lambda s, u: '{"repos": ["data/ingest", "evil/x"]}')
    assert asked.repos == ("data/ingest",) and asked.how == "chosen by the model"
    assert r.resolve("x", [], ask=None).repos == ()


def test_resolve_failures_leave_the_repo_unresolved():
    r = RepoResolver(Host(["a/b", "c/d"]), FakeClock(T0))
    assert r.resolve("x", [], ask=lambda s, u: "not json").repos == ()
    assert r.resolve("x", [], ask=lambda s, u: '["a/b"]').repos == ()

    def boom(s, u):
        raise RuntimeError("no script")

    assert r.resolve("x", [], ask=boom).repos == ()
    down = RepoResolver(Host([], fail=True), FakeClock(T0 + timedelta(days=1)))
    assert down.resolve("data/ingest", ["data/*"], ask=None).repos == ()


def test_shortlist_prefers_repos_whose_names_appear():
    many = [f"group/repo{i}" for i in range(MAX_PROMPT_CANDIDATES + 50)] + ["data/ingest"]
    short = shortlist_for("the ingest job fails", many)
    assert len(short) == MAX_PROMPT_CANDIDATES and short[0] == "data/ingest"


def test_spend_cap_is_not_hidden_as_unresolved():
    import pytest

    from factory.ports.errors import BudgetExceeded

    def capped(s, u):
        raise BudgetExceeded("cap")

    with pytest.raises(BudgetExceeded):
        RepoResolver(Host(["a/b", "c/d"]), FakeClock(T0)).resolve("x", [], ask=capped)


def test_repo_sets_by_issue_type_and_component():
    sets = RepoSetsConfig(issue_types={"Bug": ["web/app", "qa/product-quality"]},
                          components={"config": ["platform/shared-config", "web/app"], "docs": ["docs/site"]})
    assert repo_set(sets, "bug", frozenset({"config"})) == ["web/app", "qa/product-quality", "platform/shared-config"]
    assert repo_set(sets, "Task", frozenset({"docs", "other"})) == ["docs/site"]
    assert repo_set(sets, "", frozenset()) == []
    assert repo_set(RepoSetsConfig(), "Bug", frozenset({"config"})) == []
