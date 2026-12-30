"""The hosted trackers against a local HTTP server that keeps state like the real ones."""

import json
import os
import re
import threading
import tomllib
import unittest
import urllib.parse
from dataclasses import replace
from http.server import BaseHTTPRequestHandler
from unittest import mock
from urllib.parse import parse_qs, quote, unquote, urlsplit

from factory import check
from factory.gitlab import LINKS_SECONDS, GitLabIssues
from factory.local_server import LocalServer
from factory.remote import Homes, timestamp
from factory.services import CODE, OWN_CODE, OWN_TICKETS, code, make_tracker, names, tickets
from factory.tracker import (
    CLAIMED,
    READY,
    UNRANKED,
    Branch,
    JobProgress,
    MergeRequest,
    Scope,
    ServiceError,
    TicketGone,
    mr_repo,
    named_repos,
    other_statuses,
)

T0, T1, T2 = ("2026-01-01T10:00:00Z", "2026-01-01T11:00:00Z", "2026-01-01T12:00:00Z")


class FakeService:
    """Routes are (method, path regex) -> handler(match, query, body); a handler returning None is a 404."""

    def __init__(self, routes, header):
        service = self
        self.requests = []
        self.queries = []
        self.routes = routes

        class Handler(BaseHTTPRequestHandler):
            def serve(self):
                parts = urlsplit(self.path)
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length)) if length else None
                service.requests.append((self.command, parts.path, self.headers.get(header)))
                service.queries.append(parse_qs(parts.query))
                query = {k: v[0] for k, v in parse_qs(parts.query).items()}
                answer = None
                for (method, pattern), handler in routes.items():
                    match = re.fullmatch(pattern, unquote(parts.path))
                    if method == self.command and match:
                        answer = handler(match, query, body)
                        break
                if isinstance(answer, list):
                    page, size = int(query.get("page", 1)), int(query.get("per_page", 100))
                    answer = answer[(page - 1) * size : page * size]
                moved = answer[9:] if isinstance(answer, str) and answer.startswith("moved to ") else ""
                self.send_response(404 if answer is None else 302 if moved else 200)
                if moved:
                    self.send_header("Location", moved)
                self.end_headers()
                self.wfile.write((answer if isinstance(answer, str) else json.dumps(answer)).encode())

            do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = serve

            def log_message(self, *args):
                pass

        self.server = LocalServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def check_moves(case, host, service, have, put):
    """A move and a delete, each safe to repeat, against a fake that keeps its branch names."""

    def writes(act, *args):
        before = len(service.requests)
        act("portal", *args)
        return [r[0] for r in service.requests[before:] if r[0] != "GET"]

    old, new = "ai/recur-a", "ai/P-9"
    for start, expected in (([old], ["POST", "DELETE"]), ([old, new], ["DELETE"]), ([new], [])):
        with case.subTest(start=start):
            put(start)
            case.assertEqual(writes(host.move_branch, old, new), expected)
            case.assertEqual(have(), [new])
    case.assertEqual(writes(host.delete_branch, old), [])
    case.assertEqual(writes(host.delete_branch, new), ["DELETE"])
    case.assertEqual(have(), [])


class NamedReposTest(unittest.TestCase):
    paths = {"portal": "web/portal", "billing": "web/billing"}

    def test_a_repo_line_names_repos_by_name_path_or_link(self):
        for text, found in (
            ("Repo: portal", ("portal",)),
            ("Do it\n\n- **Repos:** `billing`, and portal.\nMore", ("billing", "portal")),
            ("Repos:\n\n- web/portal\n* billing (the old one)\n\nMore\n- search", ("portal", "billing")),
            ("Repo: portal\n- billing is slow", ("portal",)),
            ("Repo: the Portal repo", ("portal",)),
            ("Repo: portal billing", ("portal", "billing")),
            ("Repo: portal + billing", ("portal", "billing")),
            ("Repo: portal: the web one", ("portal",)),
            ("Repos:\n- search\n- payroll", ("search", "payroll")),
            ("Repo: https://bb.example/scm/web/portal.git", ("portal",)),
            ("Repo: https://bb.example/projects/WEB/repos/portal/browse", ("portal",)),
            ("Repo: git@gitlab.example:web/portal.git", ("portal",)),
            ("Repo: https://gitlab.example/web/portal/-/tree/main/src", ("portal",)),
            ("repo: https://gitlab.example/web/portal.git", ("portal",)),
            ("REPO: web/billing web/billing", ("billing",)),
            ("Repo: search", ("search",)),
            ("Repo: portal, search", ("portal", "search")),
            ("Repo: other/portal", ("other/portal",)),
            ("Repo: any", ()),
            ("Repo:\n\nMore", None),
            ("The portal repo: is slow", None),
            ("portal is slow", None),
        ):
            with self.subTest(text):
                self.assertEqual(named_repos(text, self.paths), found)


class NameTest(unittest.TestCase):
    def test_the_repo_is_read_back_from_an_mr_name_and_a_branch_name_stays_whole(self):
        self.assertEqual(mr_repo(str(MergeRequest("kit", 12, "opened", "abc"))), "kit")
        branch = str(Branch("kit", "ai/T-1"))
        self.assertEqual(mr_repo(branch), branch)


class OtherStatusesTest(unittest.TestCase):

    def test_a_new_status_takes_the_others_off_and_none_takes_all_off(self):
        labels = {READY, "ai-task::passed", "ai-task::failed"}
        self.assertEqual(other_statuses(labels, "ai-task::passed"), ["ai-task::failed"])
        self.assertEqual(other_statuses(labels, ""), ["ai-task::failed", "ai-task::passed"])


class GitHubTest(unittest.TestCase):
    def setUp(self):
        self.issue = {
            "number": 12,
            "state": "open",
            "title": "Fix it",
            "body": "Repo: portal",
            "assignees": [{"login": "me"}],
            "labels": [{"name": READY}],
        }
        self.comments = [{"id": 1, "created_at": T0, "user": {"login": "me"}, "body": "hello"}]
        self.pulls, self.refs, self.runs, self.statuses = [], [], [], []
        self.detail = {"mergeable": None, "mergeable_state": "unknown"}
        issue = r"/repos/org/tickets/issues/12"
        self.service = FakeService(
            {
                ("GET", r"/repos/org/tickets/issues"): lambda m, q, b: (
                    [self.issue, {**self.issue, "number": 13, "pull_request": {}}] if q["labels"] == READY else []
                ),
                ("GET", issue): lambda m, q, b: self.issue,
                ("POST", issue + "/labels"): (
                    lambda m, q, b: self.issue["labels"].extend({"name": x} for x in b["labels"])
                    or self.issue["labels"]
                ),
                ("DELETE", issue + "/labels/(.+)"): self.unlabel,
                ("POST", issue + "/assignees"): (
                    lambda m, q, b: self.issue.update(assignees=[{"login": x} for x in b["assignees"]]) or self.issue
                ),
                ("GET", issue + "/comments"): lambda m, q, b: self.comments,
                ("POST", issue + "/comments"): (
                    lambda m, q, b: self.comments.append(
                        {"id": 2, "created_at": T1, "user": {"login": "me"}, "body": b["body"]}
                    )
                    or {}
                ),
                ("GET", r"/repos/org/portal/pulls"): lambda m, q, b: [
                    p for p in self.pulls if f"org:{p['head']['ref']}" == q["head"]
                ],
                ("GET", r"/repos/org/portal/git/matching-refs/heads/(.+)"): lambda m, q, b: [
                    r for r in self.refs if r["ref"].startswith(f"refs/heads/{m[1]}")
                ],
                ("GET", r"/repos/org/portal/issues/7/comments"): lambda m, q, b: [
                    {"id": 5, "created_at": T1, "user": {"login": "bob"}, "body": "why this?"}
                ],
                ("GET", r"/repos/org/portal/commits"): lambda m, q, b: [{"sha": "newest"}, {"sha": "older"}],
                ("GET", r"/repos/org/portal/pulls/7"): lambda m, q, b: self.detail,
                ("GET", r"/repos/org/portal/pulls/7/comments"): lambda m, q, b: [{
                    "id": 8,
                    "created_at": T1,
                    "user": {"login": "ann"},
                    "body": "rename",
                    "path": "a.py",
                    "line": 3,
                    "in_reply_to_id": None,
                    "author_association": "MEMBER",
                }],
                ("GET", r"/repos/org/portal/pulls/7/reviews"): lambda m, q, b: [
                    {"id": 6, "submitted_at": T1, "user": {"login": "bob"}, "body": "", "state": "APPROVED"},
                    {
                        "id": 7,
                        "submitted_at": T2,
                        "user": {"login": "ann"},
                        "body": "",
                        "state": "CHANGES_REQUESTED",
                        "author_association": "MEMBER",
                    },
                    {"id": 9, "user": {"login": "me"}, "body": "draft", "state": "PENDING"},
                    {
                        "id": 10,
                        "submitted_at": T2,
                        "user": {"login": "cov[bot]", "type": "Bot"},
                        "body": "81%",
                        "state": "COMMENTED",
                    },
                ],
                ("GET", r"/repos/org/portal/commits/abc/check-runs"): lambda m, q, b: {
                    "check_runs": self.page(self.runs, q)
                },
                ("GET", r"/repos/org/portal/commits/abc/status"): lambda m, q, b: {
                    "statuses": self.page(self.statuses, q)
                },
            },
            "Authorization",
        )
        self.addCleanup(self.service.close)
        patch = mock.patch.dict(os.environ, {"TEST_TOKEN": "t0ken"})
        patch.start()
        self.addCleanup(patch.stop)
        self.code = {
            "kind": "github",
            "url": self.service.url,
            "token_env": "TEST_TOKEN",
            "projects": {"portal": "org/portal"},
        }
        self.tracker = make_tracker({"tickets": {"issues": "org/tickets"}, "code": self.code}, "me")

    def page(self, items, query):
        page, size = int(query["page"]), int(query["per_page"])
        return items[(page - 1) * size : page * size]

    def unlabel(self, match, query, body):
        self.issue["labels"] = [x for x in self.issue["labels"] if x["name"] != match[1]]
        return self.issue["labels"]

    def pull(self, branch="ai/GH-12", **fields):
        self.pulls.append(
            {"number": 7, "state": "open", "merged_at": None, "head": {"ref": branch, "sha": "abc"}, **fields}
        )

    def test_reads_ready_issues_in_scope_and_skips_pull_requests(self):
        ready = self.tracker.ready(Scope("mine", "me", frozenset({"GH"}), frozenset({"portal"})))
        self.assertEqual([(t.key, t.repos, t.assignee) for t in ready], [("GH-12", ("portal",), "me")])
        self.assertEqual({r[2] for r in self.service.requests}, {"Bearer t0ken"})

    def test_an_issue_is_linked_to_the_one_it_waits_for_by_that_ones_own_id(self):
        issues, sent = r"/repos/org/tickets/issues", []
        self.service.routes["GET", issues + "/7"] = lambda m, q, b: {**self.issue, "number": 7, "id": 9007}
        with self.assertRaisesRegex(ServiceError, "no issue dependencies"):
            self.tracker.link("GH-12", "GH-7")
        self.service.routes["POST", issues + "/12/dependencies/blocked_by"] = lambda m, q, b: sent.append(b) or {}
        self.tracker.link("GH-12", "GH-7")
        self.assertEqual(sent, [{"issue_id": 9007}])

    def blocked_issue(self, *blockers, count):
        self.issue["issue_dependencies_summary"] = {"blocked_by": count, "total_blocked_by": len(blockers)}
        self.service.routes["GET", r"/repos/org/tickets/issues/12/dependencies/blocked_by"] = lambda m, q, b: list(
            blockers
        )

    def look(self):
        """What one look for work asks: the paths, and what blocks the one ready issue."""
        before = len(self.service.requests)
        (ticket,) = self.tracker.ready(Scope("mine", "me", frozenset({"GH"}), frozenset({"portal"})))
        found = self.tracker.blockers(ticket)
        return [r[1].rsplit("/", 1)[1] for r in self.service.requests[before:]], found

    def test_an_issue_without_links_costs_no_request_beyond_the_listing(self):
        self.assertEqual(self.look(), (["issues"], []))
        self.blocked_issue(count=0)
        self.assertEqual(self.look(), (["issues"], []))

    def test_open_blockers_are_named_and_asked_for_again_only_when_the_issue_says_they_changed(self):
        blockers = [
            {"number": 7, "state": "open", "repository_url": "https://api.github.com/repos/org/tickets"},
            {"number": 8, "state": "closed", "repository_url": "https://api.github.com/repos/org/tickets"},
            {"number": 3, "state": "open", "repository_url": "https://api.github.com/repos/other/lib"},
        ]
        self.blocked_issue(*blockers, count=2)
        named = ["GH-7", "other/lib#3"]
        self.assertEqual(self.look(), (["issues", "blocked_by"], named))
        self.assertEqual(self.look(), (["issues"], named))
        blockers[0]["state"] = "closed"
        self.blocked_issue(*blockers, count=1)
        self.assertEqual(self.look(), (["issues", "blocked_by"], ["other/lib#3"]))

    def test_a_blocker_this_account_can_not_see_still_blocks(self):
        self.blocked_issue(count=1)
        self.assertEqual(self.look()[1], ["an issue this account can't see"])

    def test_with_no_ticket_settings_each_code_repo_holds_its_own_tickets(self):
        self.code["projects"] = {"portal": "org/tickets", "search": "org/tickets"}
        self.issue["body"] = None
        self.issue["labels"] = [{"name": READY}]
        tracker = make_tracker({"code": self.code})
        found = tracker.ready(Scope("any", "me", frozenset({"portal", "search"}), frozenset({"portal", "search"})))
        self.assertEqual([(t.key, t.repos) for t in found], [("portal-12", ("portal",)), ("search-12", ("search",))])
        self.assertEqual(tracker.get("search-12"), found[1])
        self.assertEqual(replace(found[1], key="GH-12", repos=()), self.tracker.get("GH-12"))

    def test_a_ticket_whose_repo_left_the_settings_is_an_error_and_not_gone(self):
        for key in ("OLD-12", "GH-login"):
            with self.subTest(key), self.assertRaisesRegex(ServiceError, f"no repo that holds {key}"):
                self.tracker.get(key)

    def test_a_ticket_that_names_no_repo_is_taken_unless_its_branch_is_in_any_repo(self):
        self.issue["body"] = "The table is slow"
        (ticket,) = self.tracker.ready(Scope("mine", "me", frozenset({"GH"}), frozenset({"portal"})))
        self.assertEqual((ticket.repos, self.tracker.has_ai_work(ticket)), ((), False))
        for branch in ("ai/GH-12", "ai/GH-12-1"):
            self.refs = [{"ref": f"refs/heads/{branch}"}]
            self.assertTrue(self.tracker.has_ai_work(ticket), branch)

    def test_a_ticket_that_names_a_repo_the_settings_do_not_have_is_left_out_and_can_still_be_read(self):
        scope = Scope("mine", "me", frozenset({"GH"}), frozenset({"portal"}))
        for line, left in (("Repo: portal, search", "search"), ("Repo: other/portal", "other/portal")):
            self.issue["body"] = line
            self.assertEqual(self.tracker.ready(scope), [])
            self.assertEqual([why for _, why in self.tracker.left_out], [f"{left} is not one of the repos in [scope]."])
            self.assertFalse(self.tracker.has_ai_work(self.tracker.get("GH-12")))

    def test_any_repo_is_not_the_one_that_holds_the_issue(self):
        self.code["projects"] = {"portal": "org/tickets"}
        tracker = make_tracker({"code": self.code})
        for body, repos in (("Slow", ("portal",)), ("Slow\n\nRepo: any", ())):
            self.issue["body"] = body
            self.assertEqual(tracker.get("portal-12").repos, repos)

    def test_settings_that_still_say_where_a_tickets_repos_are_load(self):
        old = {"kind": "github", "issues": "org/tickets", "project": "GH", "default_repos": ["portal"]}
        self.assertEqual(make_tracker({"tickets": old, "code": self.code}).get("GH-12").repos, ("portal",))
        self.issue["body"] = None
        self.assertEqual(make_tracker({"tickets": old, "code": self.code}).get("GH-12").repos, ())
        with mock.patch.dict(os.environ, {"JIRA_TOKEN": "j"}):
            make_tracker({
                "tickets": {"kind": "jira", "url": "http://jira", "repo_field": "components"},
                "code": self.code,
            })

    def test_labels_comments_and_assignment_round_trip(self):
        self.tracker.add_label("GH-12", CLAIMED)
        self.assertEqual(self.tracker.get("GH-12").labels, {READY, CLAIMED})
        self.tracker.remove_label("GH-12", CLAIMED)
        self.tracker.remove_label("GH-12", CLAIMED)
        self.assertNotIn(CLAIMED, self.tracker.get("GH-12").labels)
        self.tracker.assign("GH-12", "ann")
        self.assertEqual(self.tracker.get("GH-12").assignee, "ann")
        self.tracker.comment("GH-12", "[factory] hi")
        self.assertEqual([c["text"] for c in self.tracker.comments("GH-12")], ["hello", "[factory] hi"])

    def as_test_factory(self):
        tickets = {"issues": "org/tickets", "labels": "ai-test"}
        return make_tracker({"tickets": tickets, "code": self.code}, "me")

    def names(self):
        return {label["name"] for label in self.issue["labels"]}

    def test_a_test_factory_and_the_real_one_do_not_see_each_others_tickets(self):
        scope, trial = Scope("mine", "me", frozenset({"GH"}), frozenset({"portal"})), self.as_test_factory()
        self.service.routes["GET", r"/repos/org/tickets/issues"] = lambda m, q, b: (
            [self.issue] if q["labels"] in self.names() else []
        )
        self.assertEqual((len(self.tracker.ready(scope)), trial.ready(scope), trial.left_out), (1, [], []))
        self.issue["labels"] = [{"name": "ai-test-ready"}, {"name": "bug"}]
        self.assertEqual((self.tracker.ready(scope), len(trial.ready(scope))), ([], 1))
        self.assertEqual(trial.get("GH-12").labels, {READY, "bug"})

        self.issue["labels"].append({"name": CLAIMED})
        self.assertEqual(trial.ready(scope), [])
        self.assertIn("real factory", trial.left_out[0][1])
        self.assertFalse(scope.admits(trial.get("GH-12")))

    def test_a_test_factory_writes_only_its_own_labels(self):
        trial = self.as_test_factory()
        self.issue["labels"] = [{"name": "ai-test-ready"}, {"name": CLAIMED}]
        trial.add_label("GH-12", CLAIMED)
        self.assertEqual(self.names(), {"ai-test-ready", "ai-test-claimed", CLAIMED})
        trial.remove_label("GH-12", CLAIMED)
        self.assertEqual(self.names(), {"ai-test-ready", CLAIMED})
        trial.comment("GH-12", "[factory] released: a person removed ai-claimed.")
        self.assertEqual(self.comments[-1]["body"], "[factory] released: a person removed ai-test-claimed.")
        self.assertEqual(trial.comments("GH-12")[-1]["text"], "[factory] released: a person removed ai-claimed.")

        self.pull()
        there, base = ["ai-task::failed", "ai-test-task::failed"], r"/repos/org/portal/issues/7/labels"
        self.service.routes.update({
            ("GET", base): lambda m, q, b: [{"name": name} for name in there],
            ("POST", base): lambda m, q, b: there.extend(b["labels"]) or [],
            ("DELETE", base + "/(.+)"): lambda m, q, b: there.remove(urllib.parse.unquote(m[1])) or [],
        })
        trial.mark("GH-12", "ai-task::passed")
        self.assertEqual(there, ["ai-task::failed", "ai-test-task::passed"])
        trial.mark("GH-12", "")
        self.assertEqual(there, ["ai-task::failed"])

    def test_completed_tickets_are_asked_for_by_label_and_person(self):
        asked = []
        self.service.routes["GET", r"/repos/org/tickets/issues"] = lambda m, q, b: asked.append(q) or [self.issue] * 150
        self.assertEqual(
            (len(self.tracker.completed("me", True)), len(self.tracker.completed("me", False))), (150, 100)
        )
        self.as_test_factory().completed("me", False)
        self.assertEqual([q["labels"] for q in asked], ["ai-complete"] * 3 + ["ai-test-complete"])
        self.assertEqual({(q["assignee"], q["state"], q["sort"]) for q in asked}, {("me", "all", "updated")})

    def test_a_label_set_that_could_be_anybodys_is_refused(self):
        for name in ("test", "ai_test", "", "ai-", 3):
            with self.subTest(name), self.assertRaisesRegex(SystemExit, "labels should be"):
                make_tracker({"tickets": {"issues": "org/tickets", "labels": name}, "code": self.code}, "me")

    def test_a_status_goes_on_the_open_pull_request_alone_and_leaves_its_other_labels(self):
        self.pull()
        there, base = ["bug", "ai-task::failed"], r"/repos/org/portal/issues/7/labels"
        self.service.routes.update({
            ("GET", base): lambda m, q, b: [{"name": name} for name in there],
            ("POST", base): lambda m, q, b: there.extend(b["labels"]) or [],
            ("DELETE", base + "/(.+)"): lambda m, q, b: there.remove(urllib.parse.unquote(m[1])) or [],
        })
        for status, left in (("ai-task::passed", ["bug", "ai-task::passed"]), ("", ["bug"])):
            for _ in range(2):
                self.tracker.mark("GH-12", status)
                self.assertEqual(there, left)
        self.assertEqual(self.tracker.get("GH-12").labels, {READY})
        del self.service.routes["POST", base]
        with self.assertRaisesRegex(ServiceError, "doesn't let this account label portal MR 7"):
            self.tracker.mark("GH-12", "ai-task::passed")
        self.pulls[0]["state"] = "closed"
        self.tracker.mark("GH-12", "ai-task::passed")
        self.assertEqual(there, ["bug"])

    def test_the_issue_and_the_pull_request_carry_their_own_links(self):
        self.issue["html_url"] = "https://github.com/org/tickets/issues/12"
        self.pull(html_url="https://github.com/org/portal/pull/7")
        ticket = self.tracker.get("GH-12")
        self.assertEqual((ticket.title, ticket.status), ("Fix it", "Open"))
        self.assertEqual(
            [ticket.url, *(mr.url for mr in self.tracker.mrs(ticket))],
            ["https://github.com/org/tickets/issues/12", "https://github.com/org/portal/pull/7"],
        )

    def test_pushed_branches_are_found_with_or_without_a_pull_request(self):
        self.refs = [{"ref": f"refs/heads/ai/GH-12{end}"} for end in ("", "-2", "3")]
        ticket = self.tracker.get("GH-12")
        self.assertEqual(
            [(b.repo, b.name, b.url) for b in self.tracker.branches(ticket)],
            [("portal", name, f"{self.service.url}/org/portal/tree/{name}") for name in ("ai/GH-12", "ai/GH-12-2")],
        )
        self.pull()
        self.assertEqual([mr.branch for mr in self.tracker.mrs(ticket)], ["ai/GH-12"])

    def test_a_deleted_issue_is_gone(self):
        with self.assertRaises(TicketGone):
            self.tracker.get("GH-99")

    def test_a_branch_is_moved_and_deleted_and_both_can_be_repeated(self):
        git = r"/repos/org/portal/git"
        shas, posted = {"heads/ai/recur-a": {"object": {"sha": "old-tip"}}}, []
        self.service.routes.update({
            ("GET", git + "/ref/(.+)"): lambda m, q, b: shas.get(m[1]),
            ("POST", git + "/refs"): (
                lambda m, q, b: posted.append(b["sha"]) or self.refs.append({"ref": b["ref"]}) or {}
            ),
            ("DELETE", git + "/refs/heads/(.+)"): lambda m, q, b: self.refs.remove({"ref": f"refs/heads/{m[1]}"}) or {},
        })
        check_moves(
            self,
            self.tracker,
            self.service,
            lambda: [r["ref"].removeprefix("refs/heads/") for r in self.refs],
            lambda names: self.refs.__setitem__(slice(None), [{"ref": f"refs/heads/{n}"} for n in names]),
        )
        self.assertEqual(posted, ["old-tip"])

    def test_ai_work_is_this_tickets_branch_and_not_a_longer_key(self):
        ticket = self.tracker.get("GH-12")
        self.refs = [{"ref": "refs/heads/ai/GH-123"}]
        self.assertFalse(self.tracker.has_ai_work(ticket))
        self.refs.append({"ref": "refs/heads/ai/GH-12-2"})
        self.assertTrue(self.tracker.has_ai_work(ticket))

    def test_a_repo_the_ticket_does_not_name_counts_once_its_agent_changed_it(self):
        self.code["projects"]["kit"] = "org/portal"
        self.pull()
        for also, repos in (([], ["portal"]), (["portal", "kit"], ["portal", "kit"])):
            settings = {"tickets": {"issues": "org/tickets"}, "code": self.code}
            tracker = make_tracker(settings, "me", lambda _, also=also: also)
            self.assertEqual([mr.repo for mr in tracker.mrs(tracker.get("GH-12"))], repos)

    def test_merged_means_every_pull_request_of_the_ticket_is_done(self):
        self.issue["state"] = "closed"
        self.pull(state="closed", merged_at=T2)
        self.assertEqual((self.tracker.get("GH-12").merged, self.tracker.get("GH-12").open_mr), (True, False))
        self.pull(branch="ai/GH-12-1")
        self.assertEqual((self.tracker.get("GH-12").merged, self.tracker.get("GH-12").open_mr), (False, True))

    def test_changes_say_where_a_comment_is_and_whether_a_reviewer_wrote_it(self):
        self.pull()
        found = self.tracker.changes("GH-12", 0)
        self.assertEqual(
            [(e["text"], e.get("where"), e.get("thread"), e.get("reviewer")) for e in found],
            [
                ("hello", None, None, None),
                ("why this?", None, None, False),
                ("rename", "a.py:3", "8", True),
                ("Requested changes.", None, None, True),
            ],
        )
        self.assertEqual(self.tracker.changes("GH-12", 2e9), [])

    def test_a_commit_without_a_ci_file_is_told_apart(self):
        self.pull(base={"ref": "main"})
        (mr,) = self.tracker.mrs(self.tracker.get("GH-12"))
        held = {"main": {"": ["main.py"]}, "abc": {"": ["main.py"]}}

        def listing(match, query, body):
            found = held[query["ref"]].get(match[1].strip("/"))
            return None if found is None else [{"path": path} for path in found]

        self.service.routes["GET", r"/repos/org/portal/contents(.*)"] = listing
        self.service.routes["GET", r"/repos/org/portal/pulls/7"] = lambda m, q, b: self.pulls[0]
        self.assertFalse(self.tracker.ci_files(mr))
        held["abc"] = {"": [".github"], ".github": [".github/workflows"], ".github/workflows": []}
        held["abc"][".github/workflows"] = [".github/workflows/ci.yml"]
        self.assertTrue(self.tracker.ci_files(mr))

    def test_ci_is_one_run_made_of_every_check(self):
        self.pull()
        (mr,) = self.tracker.mrs(self.tracker.get("GH-12"))
        self.assertIsNone(self.tracker.ci(mr))
        done = {"name": "test", "status": "completed", "conclusion": "success", "started_at": T0, "completed_at": T1}
        self.runs = [done, {**done, "name": "slow", "status": "in_progress", "conclusion": None, "completed_at": None}]
        self.assertEqual((self.tracker.ci(mr).status, self.tracker.ci(mr).queued), ("running", False))
        waiting = {**done, "status": "queued", "conclusion": None, "completed_at": None}
        self.runs = [waiting, {**waiting, "name": "slow"}]
        self.assertEqual((self.tracker.ci(mr).status, self.tracker.ci(mr).queued), ("running", True))
        self.runs = [done, {**waiting, "name": "slow"}]
        self.assertFalse(self.tracker.ci(mr).queued)
        self.runs = [done, {**done, "name": "slow", "completed_at": T2}]
        run = self.tracker.ci(mr)
        self.assertEqual((run.status, run.finished - run.started), ("passed", 7200))
        self.runs = [done, {**done, "name": "lint", "conclusion": "failure"}]
        self.assertEqual((self.tracker.ci(mr).status, self.tracker.ci(mr).detail), ("failed", "lint"))

    def test_each_actions_job_in_progress_says_which_step_it_is_on(self):
        def step(name, status):
            return {"name": name, "status": status}

        self.pull()
        (mr,) = self.tracker.mrs(self.tracker.get("GH-12"))
        repo = "/repos/org/portal/actions/runs"
        jobs = [
            {
                "name": "test",
                "status": "in_progress",
                "steps": [step("Set up job", "completed"), step("Run tests", "in_progress"), step("Upload", "pending")],
            },
            {
                "name": "lint",
                "status": "in_progress",
                "steps": [step("Set up job", "completed"), step("Lint", "queued")],
            },
            {"name": "docs", "status": "in_progress"},
            {"name": "build", "status": "completed", "steps": [step("Set up job", "completed")]},
        ]
        asked = []
        self.service.routes.update({
            ("GET", repo): (
                lambda m, q, b: asked.append(q["head_sha"])
                or {
                    "workflow_runs": self.page(
                        [{"id": 1, "status": "in_progress"}, {"id": 2, "status": "completed"}], q
                    )
                }
            ),
            ("GET", repo + "/1/jobs"): lambda m, q, b: {"jobs": self.page(jobs, q)},
        })
        self.assertEqual(
            self.tracker.progress(mr),
            [JobProgress("test", 2, 3, "Run tests"), JobProgress("lint", 2, 2, "Lint"), JobProgress("docs", 0, 0)],
        )
        self.assertEqual(asked, ["abc"])

    def test_a_status_another_ci_system_posted_counts_like_a_check(self):
        self.pull()
        (mr,) = self.tracker.mrs(self.tracker.get("GH-12"))
        done = {"name": "test", "status": "completed", "conclusion": "success", "started_at": T0, "completed_at": T1}
        for state, seen in (("pending", "running"), ("success", "passed"), ("failure", "failed"), ("error", "failed")):
            self.statuses = [{"context": "jenkins", "state": state, "created_at": T1, "updated_at": T2}]
            for self.runs in ([], [done]):
                with self.subTest(state, checks=len(self.runs)):
                    run = self.tracker.ci(mr)
                    self.assertEqual((run.status, run.detail), (seen, "jenkins" if seen == "failed" else ""))

    def test_a_failure_after_the_first_hundred_checks_is_seen(self):
        self.pull()
        (mr,) = self.tracker.mrs(self.tracker.get("GH-12"))
        done = {"name": "test", "status": "completed", "conclusion": "success", "started_at": T0, "completed_at": T1}
        self.runs = [done] * 100 + [{**done, "name": "last", "conclusion": "failure"}]
        self.assertEqual((self.tracker.ci(mr).status, self.tracker.ci(mr).detail), ("failed", "last"))

    def test_the_head_is_the_newest_commit(self):
        self.assertEqual(self.tracker.head("portal"), "newest")

    def test_a_conflict_is_unknown_until_github_has_worked_it_out(self):
        self.pull()
        (mr,) = self.tracker.mrs(self.tracker.get("GH-12"))
        self.assertIsNone(self.tracker.conflict(mr))
        self.detail = {"mergeable": False, "mergeable_state": "dirty"}
        self.assertTrue(self.tracker.conflict(mr))


def note(number, user, body, system=False, **extra):
    return {"id": number, "created_at": T1, "author": {"username": user}, "body": body, "system": system, **extra}


class JiraGitLabTest(unittest.TestCase):
    def setUp(self):
        self.fields = {
            "labels": [READY],
            "assignee": {"name": "me"},
            "description": "Repo: web/portal",
            "status": {"name": "In Progress", "statusCategory": {"key": "indeterminate"}},
        }
        self.comments = [
            {"id": "1", "created": "2026-01-01T10:00:00.000+0000", "author": {"name": "bob"}, "body": "hi"}
        ]
        self.mrs = []
        self.priorities = [{"name": "Blocker"}, {"name": "Normal"}]
        self.pipeline = None
        issue = r"/rest/api/2/issue/P-1"
        self.jira = FakeService(
            {
                ("GET", r"/rest/api/2/search"): self.search,
                ("GET", issue): lambda m, q, b: {"key": "P-1", "fields": self.fields},
                ("GET", r"/rest/api/2/priority"): lambda m, q, b: self.priorities,
                ("PUT", issue): self.update,
                ("PUT", issue + "/assignee"): lambda m, q, b: self.fields.update(assignee=b) or {},
                ("GET", issue + "/comment"): lambda m, q, b: {"comments": self.comments},
                ("POST", issue + "/comment"): (
                    lambda m, q, b: self.comments.append(
                        {"id": "2", "created": "2026-01-01T11:00:00.000+0000", "author": {"name": "me"}, **b}
                    )
                    or {}
                ),
            },
            "Authorization",
        )
        project = r"/api/v4/projects/web/portal"
        self.gitlab = FakeService(
            {
                ("GET", project + "/merge_requests"): lambda m, q, b: [
                    x for x in self.mrs if x["source_branch"] == q["source_branch"]
                ],
                ("GET", project + "/repository/branches"): lambda m, q, b: [
                    {"name": n} for n in ("ai/P-1", "main") if n.startswith(q["search"].lstrip("^"))
                ],
                ("GET", project + "/repository/commits"): lambda m, q, b: [{"id": "newest"}, {"id": "older"}],
                ("GET", project + "/merge_requests/3"): lambda m, q, b: {"head_pipeline": self.pipeline},
                ("GET", project + "/members/all"): lambda m, q, b: [
                    {"username": "ann", "access_level": 30},
                    {"username": "guest", "access_level": 10},
                ],
                ("GET", project + "/merge_requests/3/discussions"): lambda m, q, b: [
                    {
                        "id": "d1",
                        "notes": [note(8, "ann", "rename this", position={"new_path": "a.py", "new_line": 3})],
                    },
                    {"id": "d2", "notes": [note(9, "ann", "added 1 commit", system=True)]},
                    {"id": "d3", "notes": [note(10, "ann", "requested changes", system=True)]},
                    {"id": "d4", "notes": [note(11, "guest", "nice")]},
                    {"id": "d5", "notes": [note(12, "ann", "done already", resolved=True)]},
                ],
            },
            "PRIVATE-TOKEN",
        )
        self.addCleanup(self.jira.close)
        self.addCleanup(self.gitlab.close)
        patch = mock.patch.dict(os.environ, {"JIRA_TOKEN": "jt", "GITLAB_TOKEN": "gt"})
        patch.start()
        self.addCleanup(patch.stop)
        self.tracker = make_tracker({
            "tickets": {"kind": "jira", "url": self.jira.url},
            "code": {"kind": "gitlab", "url": self.gitlab.url, "projects": {"portal": "web/portal"}},
        })

    def search(self, match, query, body):
        keys = [f"P-{n}" for n in range(1, 131)] if f'"{READY}"' in query["jql"] else []
        start = int(query["startAt"])
        return {"total": len(keys), "issues": [{"key": k, "fields": self.fields} for k in keys[start : start + 100]]}

    def update(self, match, query, body):
        for change in body["update"]["labels"]:
            if "add" in change:
                self.fields["labels"].append(change["add"])
            else:
                self.fields["labels"] = [x for x in self.fields["labels"] if x != change["remove"]]
        return {}

    def mr(self, state):
        self.mrs = [{"iid": 3, "state": state, "sha": "abc", "has_conflicts": True, "source_branch": "ai/P-1"}]

    def test_each_tool_is_asked_for_the_label_of_the_set(self):
        self.tracker.issues.ready("ai-test-ready")
        self.assertIn('labels = "ai-test-ready"', self.jira.queries[-1]["jql"][0])
        host = GitLabIssues(self.tracker.host.api, Homes({"portal": "web/portal"}))
        asked = []
        self.gitlab.routes["GET", r"/api/v4/projects/web/portal/issues"] = lambda m, q, b: asked.append(q) or []
        host.ready("ai-test-ready")
        self.assertEqual(asked[0]["labels"], "ai-test-ready")
        host.completed("ai-complete", "me", False)
        self.assertEqual((asked[1]["labels"], asked[1]["assignee_username"]), ("ai-complete", "me"))
        self.assertNotIn("state", asked[1])
        self.tracker.completed('o"me', False)
        jql = self.jira.queries[-1]["jql"][0]
        self.assertEqual(jql, 'labels = "ai-complete" AND assignee = "o\\"me" ORDER BY updated DESC')

    def test_a_new_ticket_is_a_task_or_the_first_type_that_stands_alone(self):
        sent = []
        self.jira.routes["POST", r"/rest/api/2/issue"] = lambda m, q, b: sent.append(b["fields"]) or {"key": "P-9"}
        for kinds_there, chosen in (
            (["Sub-task", "Bug", "Task"], "2"),
            (["Sub-task", "Epic", "Story"], "2"),
            (["Sub-task", "Epic"], "1"),
        ):
            kinds = [{"id": str(at), "name": name, "subtask": at == 0} for at, name in enumerate(kinds_there)]
            self.jira.routes["GET", r"/rest/api/2/project/P"] = lambda m, q, b, all=kinds: {"issueTypes": all}
            self.assertEqual(self.tracker.create("P", "Fix it", "Now"), "P-9")
            self.assertEqual(sent[-1]["issuetype"], {"id": chosen})
        self.jira.routes["GET", r"/rest/api/2/project/P"] = lambda m, q, b: {"issueTypes": []}
        with self.assertRaisesRegex(ServiceError, "P has no type for a new ticket"):
            self.tracker.create("P", "Fix it", "Now")
        with self.assertRaisesRegex(ServiceError, "Jira doesn't show project GONE"):
            self.tracker.create("GONE", "Fix it", "Now")

    def test_a_link_is_one_that_reads_back_as_blocked_by(self):
        """Jira shows the link's inward issue on the outward one."""

        def link(match, query, body):
            kind = {"name": body["type"]["name"], "inward": "is blocked by", "outward": "blocks"}
            self.assertEqual(body["outwardIssue"], {"key": "P-1"})
            self.fields["issuelinks"] = [{"type": kind, "inwardIssue": body["inwardIssue"]}]
            return ""

        self.jira.routes["POST", r"/rest/api/2/issueLink"] = link
        self.tracker.link("P-1", "P-2")
        self.assertEqual(self.tracker.blockers(self.tracker.get("P-1")), ["P-2"])

    def test_reads_every_page_and_maps_the_gitlab_path_to_the_repo_name(self):
        ready = self.tracker.ready(Scope("mine", "me", frozenset({"P"}), frozenset({"portal"})))
        self.assertEqual(len(ready), 130)
        self.assertEqual(ready[0].repos, ("portal",))

    def test_labels_comments_and_assignment_round_trip(self):
        self.tracker.add_label("P-1", CLAIMED)
        self.assertEqual(self.tracker.get("P-1").labels, {READY, CLAIMED})
        self.tracker.remove_label("P-1", READY)
        self.tracker.assign("P-1", "ann")
        ticket = self.tracker.get("P-1")
        self.assertEqual((ticket.labels, ticket.assignee), ({CLAIMED}, "ann"))
        self.tracker.comment("P-1", "[factory] hi")
        self.assertEqual([c["text"] for c in self.tracker.comments("P-1")], ["hi", "[factory] hi"])
        with self.assertRaises(TicketGone):
            self.tracker.comment("P-9", "x")

    def test_a_status_goes_on_the_open_merge_request_and_nothing_is_sent_twice(self):
        self.mr("opened")
        there, sent = {"bug", "ai-task::failed"}, []

        def change(match, query, body):
            sent.append(body)
            there.difference_update(body.get("remove_labels", "").split(","))
            there.update(body["add_labels"].split(",") if "add_labels" in body else [])
            return {}

        one = r"/api/v4/projects/web/portal/merge_requests/3"
        self.gitlab.routes["GET", one] = lambda m, q, b: {"labels": sorted(there)}
        self.gitlab.routes["PUT", one] = change
        for status in ("ai-task::passed", "ai-task::passed", "", ""):
            self.tracker.mark("P-1", status)
        self.assertEqual((there, len(sent)), ({"bug"}, 2))
        self.assertEqual(sent[0], {"add_labels": "ai-task::passed", "remove_labels": "ai-task::failed"})

    def test_the_ticket_and_the_merge_request_carry_their_own_links(self):
        self.mr("opened")
        self.mrs[0]["web_url"] = "https://gitlab.x/web/portal/-/merge_requests/3"
        ticket = self.tracker.get("P-1")
        self.assertEqual(
            [ticket.url, *(mr.url for mr in self.tracker.mrs(ticket))],
            [f"{self.jira.url}/browse/P-1", "https://gitlab.x/web/portal/-/merge_requests/3"],
        )

    def test_a_branch_is_moved_and_deleted_and_both_can_be_repeated(self):
        branches = r"/api/v4/projects/web/portal/repository/branches"
        names: list[str] = []
        self.gitlab.routes.update({
            ("GET", branches): lambda m, q, b: [{"name": n} for n in names if n.startswith(q["search"][1:])],
            ("POST", branches): lambda m, q, b: names.append(q["branch"]) or {},
            ("DELETE", branches + "/(.+)"): lambda m, q, b: names.remove(m[1]) or {},
        })
        check_moves(self, self.tracker, self.gitlab, lambda: names, lambda new: names.__setitem__(slice(None), new))

    def test_a_pushed_branch_is_found_and_matches_its_merge_request(self):
        self.mr("opened")
        ticket = self.tracker.get("P-1")
        self.assertEqual([(b.repo, b.name) for b in self.tracker.branches(ticket)], [("portal", "ai/P-1")])
        self.assertEqual([mr.branch for mr in self.tracker.mrs(ticket)], ["ai/P-1"])

    def test_the_head_is_the_newest_commit(self):
        self.assertEqual(self.tracker.head("portal"), "newest")

    def test_a_conflict_is_unknown_until_gitlab_has_worked_it_out(self):
        self.mr("opened")
        ticket = self.tracker.get("P-1")
        for status, conflict in (("checking", None), ("unchecked", None), ("cannot_be_merged", True)):
            self.mrs[0]["merge_status"] = status
            self.assertEqual([self.tracker.conflict(mr) for mr in self.tracker.mrs(ticket)], [conflict])

    def test_closed_ticket_joins_its_merge_requests(self):
        self.fields["status"] = {"statusCategory": {"key": "done"}}
        self.assertTrue(self.tracker.has_ai_work(self.tracker.get("P-1")))
        self.mr("opened")
        self.assertEqual((self.tracker.get("P-1").merged, self.tracker.get("P-1").open_mr), (False, True))
        self.mr("merged")
        self.assertEqual((self.tracker.get("P-1").merged, self.tracker.get("P-1").open_mr), (True, False))

    def test_changes_hold_open_threads_with_their_place_and_who_can_push(self):
        self.mr("opened")
        self.assertEqual(
            [(e["author"], e["text"], e.get("where"), e.get("reviewer")) for e in self.tracker.changes("P-1", 0)],
            [
                ("bob", "hi", None, None),
                ("ann", "rename this", "a.py:3", True),
                ("ann", "requested changes", None, True),
                ("guest", "nice", None, False),
            ],
        )
        self.assertEqual({r[2] for r in self.gitlab.requests}, {"gt"})
        self.assertEqual({r[2] for r in self.jira.requests}, {"Bearer jt"})

    def test_a_project_without_a_ci_file_is_told_apart(self):
        self.mr("opened")
        (mr,) = self.tracker.mrs(self.tracker.get("P-1"))
        project, files = {}, {"main": [{"path": "main.py"}], mr.sha: [{"path": "main.py"}]}
        routes = self.tracker.host.api
        answers = {"": project, f"/merge_requests/{mr.number}": {"target_branch": "main"}}

        def call(method, path, /, body=None, **params):
            rest = path.removeprefix(self.tracker.host._base(mr.repo))
            return files[params["ref"]] if rest == "/repository/tree" else answers[rest]

        with mock.patch.object(routes, "call", call):
            self.assertFalse(self.tracker.ci_files(mr))
            files[mr.sha] = [{"path": ".gitlab-ci.yml"}]
            self.assertTrue(self.tracker.ci_files(mr))
            project["ci_config_path"] = "ci/main.yml"
            self.assertIsNone(self.tracker.ci_files(mr))

    def test_ci_is_the_newest_pipeline_of_the_newest_commit(self):
        self.mr("opened")
        (mr,) = self.tracker.mrs(self.tracker.get("P-1"))
        self.assertTrue(self.tracker.conflict(mr))
        self.assertIsNone(self.tracker.ci(mr))
        self.pipeline = {
            "id": 4,
            "sha": "old",
            "ref": "ai/P-1",
            "status": "success",
            "created_at": T0,
            "updated_at": T1,
        }
        self.assertIsNone(self.tracker.ci(mr))
        self.pipeline.update(ref="refs/merge-requests/3/merge", finished_at=T2)
        run = self.tracker.ci(mr)
        self.assertEqual((run.status, run.finished - run.started), ("passed", 7200))
        self.pipeline.update(sha="abc", ref="ai/P-1", status="waiting_for_resource")
        self.assertEqual((self.tracker.ci(mr).status, self.tracker.ci(mr).started), ("running", timestamp(T0)))
        self.assertTrue(self.tracker.ci(mr).queued)
        self.pipeline.update(status="running")
        self.assertEqual((self.tracker.ci(mr).status, self.tracker.ci(mr).queued), ("running", False))

    def test_each_running_job_says_its_place_in_the_pipeline(self):
        self.mr("opened")
        (mr,) = self.tracker.mrs(self.tracker.get("P-1"))
        self.assertEqual(self.tracker.progress(mr), [])
        self.pipeline = {"id": 4, "sha": "abc", "ref": "ai/P-1", "status": "running", "created_at": T0}
        self.gitlab.routes["GET", "/api/v4/projects/web/portal/pipelines/4/jobs"] = lambda m, q, b: [
            {"id": 23, "name": "deploy", "status": "created"},
            {"id": 22, "name": "browser", "status": "running"},
            {"id": 21, "name": "unit", "status": "running"},
            {"id": 20, "name": "build", "status": "success"},
        ]
        self.assertEqual(self.tracker.progress(mr), [JobProgress("unit", 2, 4), JobProgress("browser", 3, 4)])

    def test_an_is_blocked_by_link_to_an_open_issue_blocks_and_comes_with_the_ticket(self):
        def link(key, category, inward="is blocked by", end="inwardIssue"):
            other = {"key": key, "fields": {"status": {"statusCategory": {"key": category}}}}
            return {"type": {"inward": inward}, end: other}

        self.fields["issuelinks"] = [
            link("P-2", "indeterminate"),
            link("P-3", "done"),
            link("P-4", "new", inward="relates to"),
            link("P-5", "new", end="outwardIssue"),
        ]
        ticket = self.tracker.get("P-1")
        before = len(self.jira.requests)
        self.assertEqual(self.tracker.blockers(ticket, fresh=True), ["P-2"])
        self.assertEqual(len(self.jira.requests), before)
        del self.fields["issuelinks"]
        self.assertEqual(self.tracker.blockers(self.tracker.get("P-1")), [])

    def test_a_priority_that_cant_be_looked_up_counts_as_the_lowest(self):
        self.priorities = None
        self.fields["priority"] = {"name": "Blocker"}
        self.assertEqual(self.tracker.get("P-1").rank, UNRANKED)

    def test_ticket_text_covers_the_configured_fields(self):
        self.fields.update(summary="Fix it", description=None)
        self.assertEqual(self.tracker.get("P-1").status, "In Progress")
        self.assertEqual((self.tracker.get("P-1").priority, self.tracker.get("P-1").rank), ("", UNRANKED))
        for name, rank in (("Normal", 1), ("Blocker", 0), ("New", UNRANKED)):
            self.fields["priority"] = {"name": name}
            self.assertEqual((self.tracker.get("P-1").priority, self.tracker.get("P-1").rank), (name, rank))
        self.assertEqual((self.tracker.get("P-1").text, self.tracker.get("P-1").title), ("Fix it\n", "Fix it"))
        self.assertEqual(self.tracker.get("P-1").created, 0)
        self.fields["created"] = "2026-03-01T10:00:00.000+0000"
        self.assertEqual(self.tracker.get("P-1").created, timestamp("2026-03-01T10:00:00+00:00"))


class GitLabIssuesTest(unittest.TestCase):
    def setUp(self):
        self.issue = {
            "iid": 12,
            "state": "opened",
            "title": "Fix it",
            "description": None,
            "assignees": [],
            "labels": [READY],
            "web_url": "https://gitlab.x/web/portal/-/issues/12",
            "created_at": T0,
        }
        self.notes = [note(1, "bob", "hello"), note(2, "bob", "changed the description", system=True)]
        self.users = {"me": 5}
        project = r"/api/v4/projects/web/portal"
        issue = project + "/issues/12"
        self.service = FakeService(
            {
                ("GET", project + "/issues"): lambda m, q, b: (
                    [self.issue] * 101 if q == {**q, "labels": READY, "state": "opened"} else []
                ),
                ("GET", issue): lambda m, q, b: self.issue,
                ("PUT", issue): self.update,
                ("GET", issue + "/notes"): lambda m, q, b: self.notes,
                ("POST", issue + "/notes"): lambda m, q, b: self.notes.append(note(3, "me", b["body"])) or {},
                ("GET", r"/api/v4/users"): lambda m, q, b: [
                    {"id": n, "username": u} for u, n in self.users.items() if u == q["username"]
                ],
            },
            "PRIVATE-TOKEN",
        )
        self.addCleanup(self.service.close)
        patch = mock.patch.dict(os.environ, {"GITLAB_TOKEN": "gt"})
        patch.start()
        self.addCleanup(patch.stop)
        self.issues = tickets(
            {"code": {"kind": "gitlab", "url": self.service.url, "projects": {"portal": "web/portal"}}}
        )

    def update(self, match, query, body):
        gone = body.get("remove_labels", "").split(",")
        self.issue["labels"] = [x for x in self.issue["labels"] if x not in gone]
        self.issue["labels"] += [body["add_labels"]] if "add_labels" in body else []
        names = {n: u for u, n in self.users.items()}
        if "assignee_ids" in body:
            self.issue["assignees"] = [{"username": names[n]} for n in body["assignee_ids"]]
        return self.issue

    def links(self, *links):
        path = ("GET", r"/api/v4/projects/web/portal/issues/12/links")
        self.service.routes[path] = lambda m, q, b: list(links)

    def asked(self, fresh=False):
        """(how many requests it took, what blocks the issue) with the issue as it is listed now."""
        ticket = self.issues.get("portal-12")
        before = len(self.service.requests)
        found = self.issues.blockers(ticket, fresh)
        return len(self.service.requests) - before, found

    def test_a_ticket_is_linked_to_the_one_it_waits_for_where_the_tier_has_that(self):
        with self.assertRaisesRegex(ServiceError, "no such links"):
            self.issues.link("portal-12", "portal-7")
        sent = []
        path = ("POST", r"/api/v4/projects/web/portal/issues/12/links")
        self.service.routes[path] = lambda m, q, b: sent.append(b) or {}
        self.issues.link("portal-12", "portal-7")
        self.assertEqual(
            [(b["target_project_id"], int(b["target_issue_iid"]), b["link_type"]) for b in sent],
            [("web/portal", 7, "is_blocked_by")],
        )

    def test_an_unchanged_issue_without_blockers_is_asked_about_once(self):
        self.links({"iid": 7, "state": "opened", "link_type": "relates_to"})
        self.assertEqual((self.asked(), self.asked()), ((1, []), (0, [])))
        self.links({"iid": 7, "state": "opened", "link_type": "is_blocked_by"})
        self.issue["updated_at"] = T1
        self.assertEqual(self.asked(), (1, ["issue 7 of another project"]))

    def test_a_blocker_is_asked_about_again_after_a_while_and_before_a_claim(self):
        blocker = {"iid": 7, "state": "opened", "link_type": "is_blocked_by", "references": {"full": "web/portal#7"}}
        self.links(blocker, {**blocker, "iid": 8, "state": "closed"})
        with mock.patch("factory.gitlab.time.monotonic", return_value=1000):
            self.assertEqual((self.asked(), self.asked()), ((1, ["portal-7"]), (0, ["portal-7"])))
            self.assertEqual(self.asked(fresh=True), (1, ["portal-7"]))
        blocker["state"] = "closed"
        with mock.patch("factory.gitlab.time.monotonic", return_value=1000 + LINKS_SECONDS):
            self.assertEqual(self.asked(), (1, []))

    def test_a_server_without_issue_links_blocks_nothing(self):
        self.assertEqual(self.asked(), (1, []))

    def test_every_page_of_ready_issues_is_read(self):
        found = self.issues.ready()
        self.assertEqual((len(found), found[0].key, found[0].repos), (101, "portal-12", ("portal",)))
        self.assertEqual((found[0].text, found[0].status, found[0].created), ("Fix it\n", "Open", timestamp(T0)))
        self.assertEqual({r[2] for r in self.service.requests}, {"gt"})

    def test_labels_comments_and_assignment_round_trip(self):
        self.issues.add_label("portal-12", CLAIMED)
        self.assertEqual(self.issues.get("portal-12").labels, {READY, CLAIMED})
        self.issues.remove_label("portal-12", CLAIMED)
        self.issues.remove_label("portal-12", CLAIMED)
        self.issues.assign("portal-12", "me")
        ticket = self.issues.get("portal-12")
        self.assertEqual((ticket.labels, ticket.assignee), ({READY}, "me"))
        self.issues.comment("portal-12", "[factory] hi")
        self.assertEqual(
            [(c["author"], c["text"]) for c in self.issues.comments("portal-12")],
            [("bob", "hello"), ("me", "[factory] hi")],
        )

    def test_what_is_missing_is_named(self):
        with self.assertRaisesRegex(ServiceError, "GitLab has no user ann"):
            self.issues.assign("portal-12", "ann")
        with self.assertRaises(TicketGone):
            self.issues.get("portal-99")
        self.issue["state"] = "closed"
        self.assertTrue(self.issues.get("portal-12").closed)


class BitbucketTest(unittest.TestCase):
    """Answers have the shapes in Atlassian's published description of the Data Center API."""

    def setUp(self):
        self.pulls, self.activities, self.builds = [], [], []
        self.names = ["ai/P-1", "ai/P-1-2", "feature/ai/P-1"]
        self.merge = {"conflicted": False, "outcome": "UNKNOWN", "vetoes": []}
        repo = r"/rest/api/latest/projects/WEB/repos/portal"
        self.service = FakeService(
            {
                ("GET", repo): lambda m, q, b: {"slug": "portal"},
                ("GET", r"/rest/api/latest/profile/recent/repos"): lambda m, q, b: self.page([], q),
                ("GET", repo + "/pull-requests"): lambda m, q, b: self.page(
                    (
                        [p for p in self.pulls if p["fromRef"]["id"] == q["at"]]
                        if q == {**q, "state": "ALL", "direction": "OUTGOING"}
                        else []
                    ),
                    q,
                ),
                ("GET", repo + "/branches"): lambda m, q, b: self.page(
                    [{"id": f"refs/heads/{n}", "displayId": n} for n in self.names if q["filterText"] in n], q
                ),
                ("GET", repo + "/pull-requests/7/activities"): lambda m, q, b: self.page(self.activities, q),
                ("GET", repo + "/commits"): lambda m, q, b: self.page([{"id": "newest"}, {"id": "older"}], q),
                ("GET", repo + "/pull-requests/7/merge"): lambda m, q, b: self.merge,
                ("GET", r"/rest/build-status/latest/commits/abc"): lambda m, q, b: self.page(self.builds, q),
                ("GET", r"/rest/api/latest/users"): lambda m, q, b: self.page(
                    (
                        [{"name": "ann"}]
                        if q == {
                            **q,
                            "permission.1": "REPO_WRITE",
                            "permission.1.projectKey": "WEB",
                            "permission.1.repositorySlug": "portal",
                        }
                        else []
                    ),
                    q,
                ),
            },
            "Authorization",
        )
        self.addCleanup(self.service.close)
        patch = mock.patch.dict(os.environ, {"BITBUCKET_TOKEN": "bt"})
        patch.start()
        self.addCleanup(patch.stop)
        self.host = code({"code": {"kind": "bitbucket", "url": self.service.url, "projects": {"portal": "WEB/portal"}}})

    def page(self, items, query):
        start, size = int(query.get("start", 0)), int(query.get("limit", 25))
        last = start + size >= len(items)
        return {
            "values": items[start : start + size],
            "isLastPage": last,
            "start": start,
            **({} if last else {"nextPageStart": start + size}),
        }

    def pull(self, state="OPEN", branch="ai/P-1"):
        self.pulls.append({
            "id": 7,
            "state": state,
            "links": {"self": [{"href": "https://bb.x/pr/7"}]},
            "fromRef": {"id": f"refs/heads/{branch}", "displayId": branch, "latestCommit": "abc"},
        })
        return self.host.mrs_from("portal", branch)[-1]

    def said(self, number, author, text, **extra):
        return {"id": number, "author": {"name": author}, "text": text, "createdDate": 1000 * number, **extra}

    def test_pull_requests_and_branches_are_found(self):
        for state, seen in (("OPEN", "open"), ("DECLINED", "closed"), ("MERGED", "merged")):
            mr = self.pull(state)
            self.assertEqual((mr.number, mr.state, mr.sha, mr.url), (7, seen, "abc", "https://bb.x/pr/7"))
        found = self.host.branches("portal", "ai/P-1")
        self.assertEqual([b.name for b in found], ["ai/P-1", "ai/P-1-2"])
        self.assertEqual(
            found[0].url, f"{self.service.url}/projects/WEB/repos/portal/browse?at=refs%2Fheads%2Fai%2FP-1"
        )
        self.assertEqual({r[2] for r in self.service.requests}, {"Bearer bt"})
        self.assertEqual(list(self.host.problems()), [])

    def test_a_branch_is_moved_and_deleted_and_both_can_be_repeated(self):
        repo = r"/rest/api/latest/projects/WEB/repos/portal"
        utils = r"/rest/branch-utils/latest/projects/WEB/repos/portal"
        self.service.routes.update({
            ("POST", repo + "/branches"): lambda m, q, b: self.names.append(b["name"]) or {},
            ("DELETE", utils + "/branches"): (
                lambda m, q, b: self.names.remove(b["name"].removeprefix("refs/heads/")) or {}
            ),
        })
        check_moves(
            self, self.host, self.service, lambda: self.names, lambda new: self.names.__setitem__(slice(None), new)
        )

    def test_open_comments_with_replies_and_requests_for_changes_are_news_once(self):
        mr = self.pull()
        thread = self.said(
            10,
            "ann",
            "rename this",
            anchor={"path": "a.py", "line": 3},
            comments=[self.said(11, "guest", "agreed"), self.said(12, "ann", "draft", state="PENDING")],
        )
        self.activities = [
            {"id": 1, "action": "COMMENTED", "comment": thread},
            {"id": 2, "action": "COMMENTED", "comment": thread},
            {"id": 3, "action": "COMMENTED", "comment": self.said(13, "ann", "done", threadResolved=True)},
            {"id": 4, "action": "REVIEWED", "createdDate": 14000, "user": {"name": "ann"}},
            {"id": 5, "action": "RESCOPED", "createdDate": 15000, "user": {"name": "ann"}},
            *({"id": n, "action": "OPENED"} for n in range(100, 200)),
            {"id": 6, "action": "COMMENTED", "comment": self.said(16, "ann", "on the second page")},
        ]
        self.assertEqual(
            [
                (e["at"], e["author"], e["text"], e.get("where"), e.get("thread"), e["reviewer"])
                for e in self.host.activity(mr, 0)
            ],
            [
                (10, "ann", "rename this", "a.py:3", "10", True),
                (11, "guest", "agreed", "a.py:3", "10", False),
                (14, "ann", "Requested changes.", None, None, True),
                (16, "ann", "on the second page", None, "16", True),
            ],
        )
        self.assertEqual([e["at"] for e in self.host.activity(mr, 13)], [14, 16])

    def test_the_head_is_the_newest_commit(self):
        self.assertEqual(self.host.head("portal"), "newest")

    def test_a_conflict_is_unknown_until_bitbucket_has_worked_it_out(self):
        mr = self.pull()
        self.assertIsNone(self.host.conflict(mr))
        for outcome, conflicted in (("CLEAN", False), ("CONFLICTED", True)):
            self.merge = {"conflicted": conflicted, "outcome": outcome}
            self.assertEqual(self.host.conflict(mr), conflicted)

    def test_a_repo_without_a_ci_file_is_told_apart(self):
        mr = self.pull()
        files = {"base": ["main.py"], mr.sha: ["main.py"]}

        def call(method, path, /, body=None, **params):
            if "/pull-requests/" in path:
                return {"toRef": {"latestCommit": "base"}}
            return {"children": {"values": [{"path": {"toString": name}} for name in files[params["at"]]]}}

        with mock.patch.object(self.host.api, "call", call):
            self.assertFalse(self.host.ci_files(mr))
            files["base"] = ["bitbucket-pipelines.yml"]
            self.assertTrue(self.host.ci_files(mr))

    def test_ci_is_one_run_made_of_every_build(self):
        mr = self.pull()
        self.assertIsNone(self.host.ci(mr))
        done = {"key": "test", "name": "test", "state": "SUCCESSFUL", "createdDate": 60_000, "updatedDate": 180_000}
        for state, seen in (
            ("SUCCESSFUL", "passed"),
            ("INPROGRESS", "running"),
            ("UNKNOWN", "running"),
            ("CANCELLED", "canceled"),
            ("FAILED", "failed"),
        ):
            with self.subTest(state):
                self.builds = [done] * 100 + [{**done, "name": "slow", "state": state}]
                run = self.host.ci(mr)
                self.assertEqual((run.status, run.started, run.detail), (seen, 60, "slow" if seen == "failed" else ""))
        self.assertEqual(run.finished, 180)
        self.assertEqual(self.host.progress(mr), [])


class BitbucketCloudTest(unittest.TestCase):
    """Answers have the shapes in Atlassian's published description of the Cloud API, REST 2.0."""

    ANN, GUEST = "{11111111-ann}", "{22222222-guest}"
    SHA = "abc123def456" + "0" * 28
    REPO = r"/2\.0/repositories/web/portal"

    def setUp(self):
        self.pulls, self.comments, self.participants, self.builds = [], [], [], []
        self.names = ["main", "ai/P-1", "ai/P-1-2", "feature/ai/P-1"]
        self.checks = []
        self.permissions = [
            {"permission": "write", "user": {"uuid": self.ANN, "display_name": "Ann"}},
            {"permission": "read", "user": {"uuid": self.GUEST, "display_name": "Ann"}},
        ]
        repo = self.REPO
        self.service = FakeService(
            {
                ("GET", repo): lambda m, q, b: {"full_name": "web/portal", "mainbranch": {"name": "main"}},
                ("GET", repo + "/pullrequests"): lambda m, q, b: self.page(self.pulls, q, "pullrequests"),
                ("GET", repo + "/pullrequests/7"): lambda m, q, b: {
                    **self.pulls[-1],
                    "participants": self.participants,
                },
                ("GET", repo + "/pullrequests/7/comments"): lambda m, q, b: self.page(
                    self.comments, q, "pullrequests/7/comments"
                ),
                ("GET", repo + "/pullrequests/7/mergeability/checks"): lambda m, q, b: {"values": self.checks},
                ("GET", repo + "/commit/abc123def456"): lambda m, q, b: {"hash": self.SHA},
                ("GET", repo + f"/commit/{self.SHA}/statuses"): lambda m, q, b: self.page(
                    self.builds, q, f"commit/{self.SHA}/statuses"
                ),
                ("GET", repo + "/refs/branches"): lambda m, q, b: self.page(
                    [self.branch(n) for n in self.names if q["q"].split('"')[1] in n], q, "refs/branches"
                ),
                ("GET", repo + "/refs/branches/(.+)"): lambda m, q, b: (
                    self.branch(m[1]) if m[1] in self.names else None
                ),
                ("GET", r"/2\.0/workspaces/web/permissions/repositories/portal"): lambda m, q, b: self.page(
                    self.permissions, q, ""
                ),
            },
            "Authorization",
        )
        self.addCleanup(self.service.close)
        patch = mock.patch.dict(os.environ, {"BITBUCKET_TOKEN": "bt"})
        patch.start()
        self.addCleanup(patch.stop)
        self.url = f"{self.service.url}/2.0"
        projects = {"portal": "web/portal"}
        self.host = code({"code": {"kind": "bitbucket-cloud", "url": self.url, "projects": projects}})

    def page(self, items, query, path):
        number, size = int(query.get("page", 1)), int(query.get("pagelen", 10))
        more = number * size < len(items)
        following = f"{self.service.url}/2.0/repositories/web/portal/{path}?page={number + 1}&pagelen={size}"
        if "q" in query:
            following += f"&q={quote(query['q'])}"
        return {"values": items[(number - 1) * size : number * size], **({"next": following} if more else {})}

    def branch(self, name):
        link = f"https://bitbucket.org/web/portal/branch/{name}"
        return {"name": name, "target": {"hash": "f" * 40}, "links": {"html": {"href": link}}}

    def pull(self, state="OPEN", branch="ai/P-1", **extra):
        self.pulls.append({
            "id": 7,
            "state": state,
            "links": {"html": {"href": "https://bitbucket.org/web/portal/pull-requests/7"}},
            "source": {
                "branch": {"name": branch},
                "commit": {"hash": "abc123def456"},
                "repository": {"full_name": "web/portal"},
            },
            "destination": {"branch": {"name": "main"}},
            **extra,
        })
        return self.host.mrs_from("portal", branch)[-1]

    def said(self, number, author, text, **extra):
        return {
            "id": number,
            "user": {"uuid": author, "display_name": "Ann"},
            "content": {"raw": text},
            "created_on": f"2026-01-01T00:00:{number:02}+00:00",
            **extra,
        }

    def test_pull_requests_and_branches_are_found(self):
        states = (("OPEN", "open"), ("DECLINED", "closed"), ("SUPERSEDED", "closed"), ("MERGED", "merged"))
        for state, seen in states:
            mr = self.pull(state)
            self.assertEqual((mr.number, mr.state, mr.sha, mr.base, mr.merge_sha), (7, seen, self.SHA, "main", ""))
            self.assertEqual(mr.url, "https://bitbucket.org/web/portal/pull-requests/7")
        asked = next(q for q in self.service.queries if "state" in q)
        self.assertEqual(asked["state"], ["OPEN", "MERGED", "DECLINED", "SUPERSEDED"])
        self.assertEqual(asked["q"], ['source.branch.name = "ai/P-1"'])
        found = self.host.branches("portal", "ai/P-1")
        self.assertEqual([b.name for b in found], ["ai/P-1", "ai/P-1-2"])
        self.assertEqual(found[0].url, "https://bitbucket.org/web/portal/branch/ai/P-1")
        self.assertEqual({r[2] for r in self.service.requests}, {"Bearer bt"})
        self.assertEqual(list(self.host.problems()), [])

    def test_a_pull_request_from_a_fork_is_not_the_tickets(self):
        fork = {"branch": {"name": "ai/P-1"}, "commit": {"hash": "abc123def456"}, "repository": {"full_name": "x/y"}}
        self.pull()
        self.pulls[0]["source"] = fork
        self.assertEqual(self.host.mrs_from("portal", "ai/P-1"), [])

    def test_a_merged_pull_request_gives_whole_hashes_and_asks_for_each_once(self):
        mr = self.pull("MERGED", merge_commit={"hash": "abc123def456"})
        self.assertEqual((mr.sha, mr.merge_sha), (self.SHA, self.SHA))
        self.host.find("portal", 7)
        self.assertEqual(
            [r[1] for r in self.service.requests].count("/2.0/repositories/web/portal/commit/abc123def456"), 1
        )

    def test_a_next_page_somewhere_else_is_not_asked(self):
        self.service.routes["GET", self.REPO + "/refs/branches"] = lambda m, q, b: {
            "values": [],
            "next": "https://elsewhere.test/2.0/next",
        }
        with self.assertRaisesRegex(ServiceError, "somewhere else"):
            self.host.branches("portal", "ai/P-1")

    def test_a_branch_is_moved_and_deleted_and_both_can_be_repeated(self):
        repo = self.REPO
        self.service.routes.update({
            ("POST", repo + "/refs/branches"): lambda m, q, b: self.names.append(b["name"]) or {},
            ("DELETE", repo + "/refs/branches/(.+)"): lambda m, q, b: self.names.remove(m[1]) or {},
        })
        check_moves(
            self, self.host, self.service, lambda: self.names, lambda new: self.names.__setitem__(slice(None), new)
        )

    def test_open_comments_with_replies_and_requests_for_changes_are_news_once(self):
        mr = self.pull()
        self.comments = [
            self.said(10, self.ANN, "rename this", inline={"path": "a.py", "to": 3}),
            self.said(11, self.GUEST, "agreed", parent={"id": 10}),
            self.said(12, self.ANN, "draft", parent={"id": 10}, pending=True),
            self.said(13, self.ANN, "done", resolution={"type": "comment_resolution"}),
            self.said(15, self.ANN, "in a resolved thread", parent={"id": 13}),
            self.said(17, self.ANN, "", deleted=True),
            *(self.said(n, self.ANN, "old", pending=True) for n in range(20, 80)),
            self.said(16, self.ANN, "on the second page"),
        ]
        self.participants = [
            {"user": {"uuid": self.ANN}, "state": "changes_requested", "participated_on": "2026-01-01T00:00:14+00:00"},
            {"user": {"uuid": self.GUEST}, "state": "approved", "participated_on": "2026-01-01T00:00:18+00:00"},
        ]
        start = timestamp("2026-01-01T00:00:00+00:00")
        self.assertEqual(
            [
                (e["at"] - start, e["author"], e["text"], e.get("where"), e.get("thread"), e["reviewer"])
                for e in self.host.activity(mr, 0)
            ],
            [
                (10, self.ANN, "rename this", "a.py:3", "10", True),
                (11, self.GUEST, "agreed", "a.py:3", "10", False),
                (14, self.ANN, "Requested changes.", None, None, True),
                (16, self.ANN, "on the second page", None, "16", True),
            ],
        )
        self.assertEqual([e["at"] - start for e in self.host.activity(mr, start + 13)], [14, 16])

    def test_without_admin_rights_nobody_is_a_reviewer_and_the_settings_check_says_so(self):
        mr = self.pull()
        self.comments = [self.said(10, self.ANN, "rename this")]
        with mock.patch.object(self.host.api, "_fetch", self.refuse_permissions(self.host.api._fetch)):
            self.host.api.line.usable = False
            self.assertEqual([e["reviewer"] for e in self.host.activity(mr, 0)], [False])
            (issue,) = self.host.problems()
        self.assertEqual(issue["stops"], [])
        self.assertTrue(check.warning(issue))

    def refuse_permissions(self, fetch):
        def answer(method, url, headers, data):
            code, told, body = fetch(method, url, headers, data)
            return (403 if "/permissions/" in url else code), told, body

        return answer

    def test_the_head_is_the_newest_commit_of_the_main_branch(self):
        self.assertEqual(self.host.head("portal"), "f" * 40)

    def test_a_conflict_is_unknown_until_bitbucket_can_say(self):
        mr = self.pull()
        kind = {"type": "git_mergeability_check"}
        for checks, seen in (
            ([], None),
            ([{**kind, "status": "UNKNOWN"}], None),
            ([{"type": "pullrequest_state_check", "status": "PASSED"}], None),
            ([{**kind, "status": "PASSED", "reason": "clean"}], False),
            ([{**kind, "status": "FAILED", "reason": "conflicts"}], True),
            ([{**kind, "status": "FAILED", "reason": "merge_impossible"}], True),
        ):
            with self.subTest(checks=checks):
                self.checks = checks
                self.assertIs(self.host.conflict(mr), seen)

    def test_a_repo_without_a_ci_file_is_told_apart(self):
        mr = self.pull()
        files = {"base": ["main.py"], mr.sha: ["main.py"]}

        def call(method, path, /, body=None, **params):
            if "/pullrequests/" in path:
                return {"destination": {"commit": {"hash": "base"}}}
            return {"values": [{"path": name} for name in files[path.split("/src/")[1].split("/")[0]]]}

        with mock.patch.object(self.host.api, "call", call):
            self.assertFalse(self.host.ci_files(mr))
            files["base"] = ["bitbucket-pipelines.yml"]
            self.assertTrue(self.host.ci_files(mr))

    def test_ci_is_one_run_made_of_every_build(self):
        mr = self.pull()
        self.assertIsNone(self.host.ci(mr))
        done = {
            "key": "test",
            "name": "test",
            "state": "SUCCESSFUL",
            "created_on": "1970-01-01T00:01:00+00:00",
            "updated_on": "1970-01-01T00:03:00+00:00",
        }
        for state, seen in (
            ("SUCCESSFUL", "passed"),
            ("INPROGRESS", "running"),
            ("STOPPED", "canceled"),
            ("FAILED", "failed"),
        ):
            with self.subTest(state):
                self.builds = [done] * 50 + [{**done, "name": "slow", "state": state}]
                run = self.host.ci(mr)
                self.assertEqual((run.status, run.started, run.detail), (seen, 60, "slow" if seen == "failed" else ""))
        self.assertEqual(run.finished, 180)
        self.assertEqual(self.host.progress(mr), [])

    def test_a_workspace_and_a_repo_with_its_submodules_are_listed(self):
        self.service.routes["GET", r"/2\.0/repositories/web"] = lambda m, q, b: {
            "values": [{"full_name": "web/portal"}]
        }
        self.assertEqual(self.host.repos_in("web"), [("web/portal", False)])
        self.assertEqual(self.host.repos_in("web/portal"), [("web/portal", False)])
        modules = "[submodule]\n\turl = git@bitbucket.org:web/lib.git\n"
        self.service.routes["GET", self.REPO + f"/src/{'f' * 40}/.gitmodules"] = lambda m, q, b: modules
        self.assertEqual(self.host.repos_in("web/portal"), [("web/portal", False), ("web/lib", False)])


class ChoiceTest(unittest.TestCase):
    """Any ticket tool goes with any code tool."""

    TICKETS = {
        "jira": {"kind": "jira", "url": "http://jira"},
        "github": {"kind": "github", "issues": "org/tickets"},
        "gitlab": {"kind": "gitlab", "url": "http://gitlab", "issues": "web/tickets"},
    }
    CODE = {
        "gitlab": {"kind": "gitlab", "url": "http://gitlab", "projects": {"portal": "web/portal"}},
        "github": {"kind": "github", "projects": {"portal": "org/portal"}},
        "bitbucket": {"kind": "bitbucket", "url": "http://bitbucket", "projects": {"portal": "WEB/portal"}},
        "bitbucket-cloud": {"kind": "bitbucket-cloud", "projects": {"portal": "web/portal"}},
    }
    NAMES = {"jira": "Jira", "github": "GitHub", "gitlab": "GitLab", "bitbucket": "Bitbucket"}
    NAMES["bitbucket-cloud"] = "Bitbucket"

    def test_every_pair_connects_and_has_its_names(self):
        self.assertEqual((set(self.TICKETS), set(self.CODE)), (set(OWN_TICKETS), set(OWN_CODE)))
        for ticket, mine in self.TICKETS.items():
            for kind, theirs in self.CODE.items():
                with self.subTest(f"{ticket} with {kind}"):
                    says, hosts = self.NAMES[ticket], self.NAMES[kind]
                    cfg = {"tickets": mine, "code": theirs}
                    tracker = make_tracker(cfg)
                    self.assertEqual((tracker.issues.name, tracker.host.name), (says, hosts))
                    self.assertIs(type(tracker.host), CODE[kind])
                    self.assertEqual(names(cfg), list(dict.fromkeys([says, hosts])))

    def test_tickets_use_the_codes_address_and_token_only_when_they_have_no_address(self):
        host = {**self.CODE["github"], "url": "http://code", "token_env": "CODE_TOKEN"}
        for mine, url, token in (
            ({}, "http://code", "CODE_TOKEN"),
            ({"kind": ""}, "http://code", "CODE_TOKEN"),
            ({"kind": "github", "url": "http://other"}, "http://other", "GITHUB_TOKEN"),
        ):
            with self.subTest(mine):
                api = tickets({"tickets": mine, "code": host}).api
                self.assertEqual((api.url, api.token_env), (url, token))

    def test_settings_that_cant_work_say_what_to_change(self):
        jira, gitlab, github = self.TICKETS["jira"], self.CODE["gitlab"], self.CODE["github"]
        for cfg, said in (
            ({"tickets": {"kind": "trello"}, "code": github}, r"\[tickets\] kind.*jira, github, gitlab"),
            ({"tickets": jira, "code": {"kind": "svn"}}, r"\[code\] kind.*gitlab, github, bitbucket, bitbucket-cloud"),
            ({"code": self.CODE["bitbucket"]}, r"\[tickets\] kind.*not 'bitbucket'"),
            ({"tickets": jira}, r"\[code\] kind"),
            ({}, r"\[tickets\] kind"),
            ({"tickets": {"kind": "jira"}, "code": gitlab}, r"\[tickets\] has no url"),
            ({"tickets": {"kind": "github"}, "code": gitlab}, r"\[tickets\] has no issues"),
            ({"tickets": jira, "code": {"kind": "github"}}, r"\[code\] has no projects"),
            ({"code": {**github, "projects": {"my.app": "org/my.app"}}}, "after my.app: set issues"),
            ({"tracker": {"kind": "github"}}, r"now two sections, \[tickets\] and \[code\]"),
        ):
            with self.subTest(said), self.assertRaisesRegex(SystemExit, said):
                make_tracker(cfg)

    def test_the_bitbucket_cloud_example_connects(self):
        text = (check.EXAMPLE.parent / "factory.bitbucket-cloud.example.toml").read_text()
        tracker = make_tracker(tomllib.loads(text))
        self.assertEqual((tracker.issues.name, tracker.host.api.url), ("Jira", "https://api.bitbucket.org/2.0"))

    def test_code_is_checked_even_when_the_tickets_settings_are_incomplete(self):
        self.assertEqual(code({"tickets": {"kind": "jira"}, "code": self.CODE["gitlab"]}).name, "GitLab")


if __name__ == "__main__":
    unittest.main()
