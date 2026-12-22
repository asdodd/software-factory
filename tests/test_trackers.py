"""The hosted trackers against a local HTTP server that keeps state like the real ones."""

import json
import os
import re
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock
from urllib.parse import parse_qs, unquote, urlsplit

from factory.tracker import CLAIMED, READY, Scope, TicketGone, make_tracker

T0, T1, T2 = ("2026-01-01T10:00:00Z", "2026-01-01T11:00:00Z", "2026-01-01T12:00:00Z")


class FakeService:
    """Routes are (method, path regex) -> handler(match, query, body); a handler returning None is a 404."""

    def __init__(self, routes, header):
        service = self
        self.requests = []

        class Handler(BaseHTTPRequestHandler):
            def serve(self):
                parts = urlsplit(self.path)
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length)) if length else None
                service.requests.append((self.command, parts.path, self.headers.get(header)))
                query = {k: v[0] for k, v in parse_qs(parts.query).items()}
                answer = None
                for (method, pattern), handler in routes.items():
                    match = re.fullmatch(pattern, unquote(parts.path))
                    if method == self.command and match:
                        answer = handler(match, query, body)
                        break
                if isinstance(answer, list):
                    page, size = int(query.get("page", 1)), int(query.get("per_page", 100))
                    answer = answer[(page - 1) * size:page * size]
                self.send_response(404 if answer is None else 200)
                self.end_headers()
                self.wfile.write(json.dumps(answer).encode())

            do_GET = do_POST = do_PUT = do_DELETE = serve

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class GitHubTest(unittest.TestCase):
    def setUp(self):
        self.issue = {"number": 12, "state": "open", "assignees": [{"login": "me"}],
                      "labels": [{"name": READY}, {"name": "repo:portal"}]}
        self.comments = [{"id": 1, "created_at": T0, "user": {"login": "me"}, "body": "hello"}]
        self.pulls, self.refs, self.runs = [], [], []
        issue = r"/repos/org/tickets/issues/12"
        self.service = FakeService({
            ("GET", r"/repos/org/tickets/issues"): lambda m, q, b: [
                self.issue, {**self.issue, "number": 13, "pull_request": {}}] if q["labels"] == READY else [],
            ("GET", issue): lambda m, q, b: self.issue,
            ("POST", issue + "/labels"): lambda m, q, b: self.issue["labels"].extend({"name": x} for x in b["labels"])
            or self.issue["labels"],
            ("DELETE", issue + "/labels/(.+)"): self.unlabel,
            ("POST", issue + "/assignees"): lambda m, q, b: self.issue.update(
                assignees=[{"login": x} for x in b["assignees"]]) or self.issue,
            ("GET", issue + "/comments"): lambda m, q, b: self.comments,
            ("POST", issue + "/comments"): lambda m, q, b: self.comments.append(
                {"id": 2, "created_at": T1, "user": {"login": "me"}, "body": b["body"]}) or {},
            ("GET", r"/repos/org/portal/pulls"): lambda m, q, b: [
                p for p in self.pulls if f"org:{p['head']['ref']}" == q["head"]],
            ("GET", r"/repos/org/portal/git/matching-refs/heads/(.+)"): lambda m, q, b: [
                r for r in self.refs if r["ref"].startswith(f"refs/heads/{m[1]}")],
            ("GET", r"/repos/org/portal/issues/7/comments"): lambda m, q, b: [
                {"id": 5, "created_at": T1, "user": {"login": "bob"}, "body": "why this?"}],
            ("GET", r"/repos/org/portal/pulls/7/comments"): lambda m, q, b: [],
            ("GET", r"/repos/org/portal/pulls/7/reviews"): lambda m, q, b: [
                {"id": 6, "submitted_at": T1, "user": {"login": "bob"}, "body": ""}],
            ("GET", r"/repos/org/portal/commits/abc/check-runs"): lambda m, q, b: {"check_runs": self.runs},
        }, "Authorization")
        self.addCleanup(self.service.close)
        patch = mock.patch.dict(os.environ, {"TEST_TOKEN": "t0ken"})
        patch.start()
        self.addCleanup(patch.stop)
        self.tracker = make_tracker({"kind": "github", "url": self.service.url, "token_env": "TEST_TOKEN",
                                     "issues": "org/tickets", "projects": {"portal": "org/portal"}}, "me")

    def unlabel(self, match, query, body):
        self.issue["labels"] = [x for x in self.issue["labels"] if x["name"] != match[1]]
        return self.issue["labels"]

    def pull(self, branch="ai/GH-12", **fields):
        self.pulls.append({"number": 7, "state": "open", "merged_at": None, "head": {"ref": branch, "sha": "abc"},
                           **fields})

    def test_reads_ready_issues_in_scope_and_skips_pull_requests(self):
        ready = self.tracker.ready(Scope("mine", "me", frozenset({"GH"}), frozenset({"portal"})))
        self.assertEqual([(t.key, t.repos, t.assignee) for t in ready], [("GH-12", ("portal",), "me")])
        self.assertEqual({r[2] for r in self.service.requests}, {"Bearer t0ken"})

    def test_labels_comments_and_assignment_round_trip(self):
        self.tracker.add_label("GH-12", CLAIMED)
        self.tracker.add_label("GH-12", "ai-task::in-progress")
        self.tracker.add_label("GH-12", "ai-task::needs-attention")
        labels = self.tracker.get("GH-12").labels
        self.assertEqual(labels, {READY, "repo:portal", CLAIMED, "ai-task::needs-attention"})
        self.tracker.remove_label("GH-12", CLAIMED)
        self.tracker.remove_label("GH-12", CLAIMED)
        self.assertNotIn(CLAIMED, self.tracker.get("GH-12").labels)
        self.tracker.assign("GH-12", "ann")
        self.assertEqual(self.tracker.get("GH-12").assignee, "ann")
        self.tracker.comment("GH-12", "[factory] hi")
        self.assertEqual([c["text"] for c in self.tracker.comments("GH-12")], ["hello", "[factory] hi"])

    def test_a_deleted_issue_is_gone(self):
        with self.assertRaises(TicketGone):
            self.tracker.get("GH-99")

    def test_ai_work_is_this_tickets_branch_and_not_a_longer_key(self):
        ticket = self.tracker.get("GH-12")
        self.refs = [{"ref": "refs/heads/ai/GH-123"}]
        self.assertFalse(self.tracker.has_ai_work(ticket))
        self.refs.append({"ref": "refs/heads/ai/GH-12-2"})
        self.assertTrue(self.tracker.has_ai_work(ticket))

    def test_merged_means_every_pull_request_of_the_ticket_is_done(self):
        self.issue["state"] = "closed"
        self.pull(state="closed", merged_at=T2)
        self.assertEqual((self.tracker.get("GH-12").merged, self.tracker.get("GH-12").open_mr), (True, False))
        self.pull(branch="ai/GH-12-1")
        self.assertEqual((self.tracker.get("GH-12").merged, self.tracker.get("GH-12").open_mr), (False, True))

    def test_changes_hold_comments_finished_checks_and_the_merge(self):
        self.pull(state="closed", merged_at=T2)
        self.runs = [{"name": "test", "status": "in_progress", "conclusion": None, "completed_at": None}]
        self.assertEqual([e["text"] for e in self.tracker.changes("GH-12", 0)],
                         ["hello", "why this?", "portal MR 7 was merged"])
        self.runs = [{"name": "test", "status": "completed", "conclusion": "failure", "completed_at": T1}]
        texts = [e["text"] for e in self.tracker.changes("GH-12", 0)]
        self.assertIn("portal MR 7 checks failed: test", texts)
        self.assertEqual(self.tracker.changes("GH-12", 2e9), [])


class JiraGitLabTest(unittest.TestCase):
    def setUp(self):
        self.fields = {"labels": [READY, "ai-task::in-progress"], "assignee": {"name": "me"}, "repo": ["web/portal"],
                       "status": {"statusCategory": {"key": "indeterminate"}}}
        self.comments = [{"id": "1", "created": "2026-01-01T10:00:00.000+0000", "author": {"name": "bob"},
                          "body": "hi"}]
        self.mrs = []
        issue = r"/rest/api/2/issue/P-1"
        self.jira = FakeService({
            ("GET", r"/rest/api/2/search"): self.search,
            ("GET", issue): lambda m, q, b: {"key": "P-1", "fields": self.fields},
            ("PUT", issue): self.update,
            ("PUT", issue + "/assignee"): lambda m, q, b: self.fields.update(assignee=b) or {},
            ("GET", issue + "/comment"): lambda m, q, b: {"comments": self.comments},
            ("POST", issue + "/comment"): lambda m, q, b: self.comments.append(
                {"id": "2", "created": "2026-01-01T11:00:00.000+0000", "author": {"name": "me"}, **b}) or {},
        }, "Authorization")
        project = r"/api/v4/projects/web/portal"
        self.gitlab = FakeService({
            ("GET", project + "/merge_requests"): lambda m, q, b: [
                x for x in self.mrs if x["source_branch"] == q["source_branch"]],
            ("GET", project + "/repository/branches"): lambda m, q, b: [
                {"name": n} for n in ("ai/P-1", "main") if n.startswith(q["search"].lstrip("^"))],
            ("GET", project + "/merge_requests/3/notes"): lambda m, q, b: [
                {"id": 8, "created_at": T1, "author": {"username": "ann"}, "body": "rename this", "system": False},
                {"id": 9, "created_at": T1, "author": {"username": "ann"}, "body": "added 1 commit", "system": True}],
            ("GET", project + "/merge_requests/3/pipelines"): lambda m, q, b: [
                {"id": 4, "status": "failed", "created_at": T2}, {"id": 5, "status": "running", "created_at": T2}],
        }, "PRIVATE-TOKEN")
        self.addCleanup(self.jira.close)
        self.addCleanup(self.gitlab.close)
        patch = mock.patch.dict(os.environ, {"JIRA_TOKEN": "jt", "GITLAB_TOKEN": "gt"})
        patch.start()
        self.addCleanup(patch.stop)
        self.tracker = make_tracker({"kind": "jira+gitlab", "jira": {"url": self.jira.url, "repo_field": "repo"},
                                     "gitlab": {"url": self.gitlab.url}, "projects": {"portal": "web/portal"}})

    def search(self, match, query, body):
        keys = [f"P-{n}" for n in range(1, 131)] if f'"{READY}"' in query["jql"] else []
        start = int(query["startAt"])
        return {"total": len(keys), "issues": [{"key": k, "fields": self.fields} for k in keys[start:start + 100]]}

    def update(self, match, query, body):
        for change in body["update"]["labels"]:
            if "add" in change:
                self.fields["labels"].append(change["add"])
            else:
                self.fields["labels"] = [x for x in self.fields["labels"] if x != change["remove"]]
        return {}

    def mr(self, state, merged_at=None):
        self.mrs = [{"iid": 3, "state": state, "sha": "abc", "merged_at": merged_at, "source_branch": "ai/P-1"}]

    def test_reads_every_page_and_maps_the_gitlab_path_to_the_repo_name(self):
        ready = self.tracker.ready(Scope("mine", "me", frozenset({"P"}), frozenset({"portal"})))
        self.assertEqual(len(ready), 130)
        self.assertEqual(ready[0].repos, ("portal",))

    def test_labels_comments_and_assignment_round_trip(self):
        self.tracker.add_label("P-1", "ai-task::needs-attention")
        self.assertEqual(self.tracker.get("P-1").labels, {READY, "ai-task::needs-attention"})
        self.tracker.remove_label("P-1", READY)
        self.tracker.assign("P-1", "ann")
        ticket = self.tracker.get("P-1")
        self.assertEqual((ticket.labels, ticket.assignee), ({"ai-task::needs-attention"}, "ann"))
        self.tracker.comment("P-1", "[factory] hi")
        self.assertEqual([c["text"] for c in self.tracker.comments("P-1")], ["hi", "[factory] hi"])
        with self.assertRaises(TicketGone):
            self.tracker.comment("P-9", "x")

    def test_closed_ticket_joins_its_merge_requests(self):
        self.fields["status"] = {"statusCategory": {"key": "done"}}
        self.assertTrue(self.tracker.has_ai_work(self.tracker.get("P-1")))
        self.mr("opened")
        self.assertEqual((self.tracker.get("P-1").merged, self.tracker.get("P-1").open_mr), (False, True))
        self.mr("merged", T2)
        self.assertEqual((self.tracker.get("P-1").merged, self.tracker.get("P-1").open_mr), (True, False))

    def test_changes_hold_notes_and_ended_pipelines_from_gitlab(self):
        self.mr("opened")
        self.assertEqual([(e["author"], e["text"]) for e in self.tracker.changes("P-1", 0)],
                         [("bob", "hi"), ("ann", "rename this"), ("gitlab", "portal MR 3 pipeline 4: failed")])
        self.assertEqual({r[2] for r in self.gitlab.requests}, {"gt"})
        self.assertEqual({r[2] for r in self.jira.requests}, {"Bearer jt"})


if __name__ == "__main__":
    unittest.main()
