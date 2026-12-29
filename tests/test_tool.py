"""The command that stands in for gh and glab, against a stand-in for each code tool."""

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from factory import tool
from tests.test_trackers import T0, T1, FakeService

SETTINGS = """
[tickets]
{tickets}
[code]
kind = "{kind}"
url = "{url}"
token_env = "TEST_TOKEN"
[code.projects]
portal = "org/portal"
"""


class ToolCase(unittest.TestCase):
    kind, header, tickets = "", "Authorization", ""

    def setUp(self):
        self.sent = []
        self.service = FakeService(self.routes(), self.header)
        self.addCleanup(self.service.close)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.config = self.dir / "factory.toml"
        self.config.write_text(SETTINGS.format(kind=self.kind, url=self.service.url, tickets=self.tickets))
        patch = mock.patch.dict(os.environ, {"TEST_TOKEN": "t0ken"})
        patch.start()
        self.addCleanup(patch.stop)

    def keep(self, answer):
        """A route that remembers what it was sent."""

        def handler(match, query, body):
            self.sent.append((match.string, body))
            return answer

        return handler

    def run_tool(self, *args, text=None):
        if text is not None:
            (self.dir / "text.md").write_text(text)
            args = (*args, "--file", str(self.dir / "text.md"))
        out = io.StringIO()
        with redirect_stdout(out):
            tool.main(["--config", str(self.config), *map(str, args)])
        return out.getvalue()

    def open_describe_and_reply(self):
        self.assertIn(
            "opened portal MR 7: https://x/7",
            self.run_tool("open-mr", "portal", "--branch", "ai/P-1", "--base", "main", "--title", "Fix", text="Body"),
        )
        self.run_tool("describe-mr", "portal", 7, text="New body")
        self.run_tool("reply", "portal", 7, text="[factory] done")
        self.run_tool("reply", "portal", 7, "--thread", "8", text="[factory] renamed")
        return self.sent


class BitbucketCloudToolTest(ToolCase):
    kind, tickets = "bitbucket-cloud", 'kind = "jira"\nurl = "http://127.0.0.1:1"'

    def routes(self):
        repo = r"/repositories/org/portal"
        pr = {
            "id": 7,
            "state": "OPEN",
            "title": "Fix",
            "links": {"html": {"href": "https://x/7"}},
            "source": {"branch": {"name": "ai/P-1"}, "commit": {"hash": "abc"}},
            "destination": {"branch": {"name": "main"}},
            "reviewers": [{"uuid": "{ann}", "display_name": "Ann"}],
        }
        failed = {"key": "b", "state": "FAILED", "url": "https://ci/2"}
        return {
            ("GET", repo + "/commit/abc"): lambda m, q, b: {"hash": "abc"},
            ("GET", repo + "/pullrequests/7"): lambda m, q, b: pr,
            ("POST", repo + "/pullrequests"): self.keep(pr),
            ("PUT", repo + "/pullrequests/7"): self.keep(pr),
            ("POST", repo + "/pullrequests/7/comments"): self.keep({}),
            ("GET", repo + "/commit/abc/statuses"): lambda m, q, b: {"values": [failed]},
        }

    def test_it_opens_describes_replies_and_links_failed_builds(self):
        base = "/repositories/org/portal/pullrequests"
        self.assertEqual(
            self.open_describe_and_reply(),
            [
                (
                    base,
                    {
                        "title": "Fix",
                        "description": "Body",
                        "source": {"branch": {"name": "ai/P-1"}},
                        "destination": {"branch": {"name": "main"}},
                    },
                ),
                (
                    f"{base}/7",
                    {"title": "Fix", "description": "New body", "reviewers": [{"uuid": "{ann}"}], "draft": False},
                ),
                (f"{base}/7/comments", {"content": {"raw": "[factory] done"}}),
                (f"{base}/7/comments", {"content": {"raw": "[factory] renamed"}, "parent": {"id": 8}}),
            ],
        )
        self.assertIn("https://ci/2", self.run_tool("log", "portal", 7))


class BranchOnlyTest(ToolCase):
    kind = "github"

    def routes(self):
        pull = {"number": 7, "state": "open", "merged_at": None, "head": {"ref": "ai/P-1", "sha": "abc"}}
        return {("POST", "/repos/org/portal/pulls"): self.keep(pull | {"html_url": "https://x/7"})}

    def open(self, *extra):
        return self.run_tool(
            "open-mr", "portal", "--branch", "ai/P-1", "--base", "main", "--title", "Fix", *extra, text="Body"
        )

    def test_a_branch_only_repo_gets_an_mr_only_when_a_person_asked(self):
        text = self.config.read_text().replace(
            'token_env = "TEST_TOKEN"', 'token_env = "TEST_TOKEN"\nbranch_only = ["portal"]'
        )
        self.config.write_text(text)
        with self.assertRaises(SystemExit) as refused:
            self.open()
        self.assertIn("portal is in [code] branch_only", str(refused.exception))
        self.assertEqual(self.sent, [])
        self.assertIn("opened portal MR 7", self.open("--asked"))

    def test_an_mr_goes_to_the_repos_target_branch(self):
        self.config.write_text(f'{self.config.read_text()}\n[code.targets]\nportal = "next"\n')
        with self.assertRaisesRegex(SystemExit, "pass --base next"):
            self.open()
        self.assertEqual(self.sent, [])
        self.assertIn("opened portal MR 7", self.open("--base", "next"))

    def test_each_of_the_tickets_branches_goes_into_its_own(self):
        tickets = self.dir / "tickets"
        (tickets / "P-1").mkdir(parents=True)
        self.config.write_text(
            f'{self.config.read_text()}\n[code.targets]\nportal = ["next", "release"]\n'
            f'[supervisor]\nstate_dir = "{self.dir}/state"\n[agent]\ntickets_dir = "{tickets}"\n'
        )
        with self.assertRaisesRegex(SystemExit, "takes MRs into next"):
            self.open("--base", "release")
        (tickets / "P-1" / "STATE.md").write_text("Branch: ai/P-1\nBranches: next, release\n")
        for branch, base, other in (("ai/P-1", "next", "release"), ("ai/P-1-1", "release", "next")):
            with self.assertRaisesRegex(SystemExit, f"takes MRs into {base}"):
                self.open("--branch", branch, "--base", other)
            self.assertIn("opened portal MR 7", self.open("--branch", branch, "--base", base))


class GitHubToolTest(ToolCase):
    kind = "github"

    def routes(self):
        repo = r"/repos/org/portal"
        pull = {
            "number": 7,
            "state": "open",
            "merged_at": None,
            "html_url": "https://x/7",
            "head": {"ref": "ai/portal-12", "sha": "abc"},
            "mergeable": True,
            "mergeable_state": "clean",
        }
        issue = {
            "number": 12,
            "state": "open",
            "title": "Fix it",
            "body": "Please",
            "assignees": [],
            "labels": [],
            "html_url": "https://x/12",
        }
        job = {"name": "test", "id": 5, "conclusion": "failure"}
        return {
            ("GET", repo + "/issues/12"): lambda m, q, b: issue,
            ("GET", repo + "/issues/12/comments"): lambda m, q, b: [
                {"id": 1, "created_at": T0, "user": {"login": "bob"}, "body": "When?"}
            ],
            ("POST", repo + "/issues/12/comments"): self.keep({}),
            ("GET", repo + "/pulls"): lambda m, q, b: [pull] if q["head"] == "org:ai/portal-12" else [],
            ("GET", repo + "/pulls/7"): lambda m, q, b: pull,
            ("POST", repo + "/pulls"): self.keep(pull),
            ("PATCH", repo + "/pulls/7"): self.keep(pull),
            ("GET", repo + "/issues/7/comments"): lambda m, q, b: [],
            ("GET", repo + "/pulls/7/reviews"): lambda m, q, b: [],
            ("GET", repo + "/pulls/7/comments"): lambda m, q, b: [
                {"id": 8, "created_at": T1, "user": {"login": "ann"}, "body": "rename", "path": "a.py", "line": 3}
            ],
            ("POST", repo + "/issues/7/comments"): self.keep({}),
            ("POST", repo + "/pulls/7/comments/8/replies"): self.keep({}),
            ("GET", repo + "/commits/abc/check-runs"): lambda m, q, b: {"check_runs": []},
            ("GET", repo + "/commits/abc/status"): lambda m, q, b: {
                "statuses": [{
                    "context": "jenkins",
                    "state": "failure",
                    "created_at": T0,
                    "updated_at": T1,
                    "target_url": "https://ci/1",
                }]
            },
            ("GET", repo + "/actions/runs"): lambda m, q, b: {
                "workflow_runs": [{"id": 3}] if q["head_sha"] == "abc" else []
            },
            ("GET", repo + "/actions/runs/3/jobs"): lambda m, q, b: {
                "jobs": [job, {**job, "name": "lint", "id": 6, "conclusion": "success"}]
            },
            ("GET", repo + "/actions/jobs/5/logs"): lambda m, q, b: f"moved to {self.service.url}/elsewhere",
            ("GET", "/elsewhere"): lambda m, q, b: "\n".join(f"line {n}" for n in range(300)),
        }

    def test_a_ticket_and_its_merge_requests_are_printed(self):
        said = self.run_tool("ticket", "portal-12")
        for part in ("portal-12: Fix it", "Assignee: nobody", "Repos: portal", "Please", "--- bob, ", "When?"):
            self.assertIn(part, said)
        self.assertEqual(
            self.run_tool("mrs", "portal-12"), "portal MR 7: open, ai/portal-12, CI failed (jenkins), https://x/7\n"
        )
        self.assertIn("where a.py:3, thread 8\nrename", self.run_tool("mr", "portal", 7))

    def test_it_opens_describes_and_replies(self):
        self.assertEqual(
            self.open_describe_and_reply(),
            [
                ("/repos/org/portal/pulls", {"title": "Fix", "head": "ai/P-1", "base": "main", "body": "Body"}),
                ("/repos/org/portal/pulls/7", {"body": "New body"}),
                ("/repos/org/portal/issues/7/comments", {"body": "[factory] done"}),
                ("/repos/org/portal/pulls/7/comments/8/replies", {"body": "[factory] renamed"}),
            ],
        )

    def test_only_failed_jobs_are_logged_and_the_token_stays_with_the_service(self):
        said = self.run_tool("log", "portal", 7)
        self.assertEqual((said.count("line "), "line 299" in said, "line 99\n" in said), (200, True, False))
        self.assertIn("jenkins, its last 200 lines\nhttps://ci/1", said)
        self.assertNotIn("lint", said)
        self.assertEqual(
            {(path, token) for _, path, token in self.service.requests if path.endswith(("logs", "where"))},
            {("/repos/org/portal/actions/jobs/5/logs", "Bearer t0ken"), ("/elsewhere", None)},
        )

    def test_a_comment_without_the_factorys_mark_is_not_sent(self):
        for args in (("comment", "portal-12"), ("reply", "portal", 7)):
            with self.subTest(args), self.assertRaisesRegex(SystemExit, "start the comment with"):
                self.run_tool(*args, text="Looks good")
        self.assertEqual(self.sent, [])
        self.run_tool("comment", "portal-12", text="[factory] hi")
        self.assertEqual(self.sent, [("/repos/org/portal/issues/12/comments", {"body": "[factory] hi"})])

    def test_what_is_not_there_is_said_in_a_line(self):
        for args, said in (
            (("ticket", "portal-99"), "portal-99 does not exist"),
            (("mr", "portal", 99), "can't find it"),
        ):
            with self.subTest(args), self.assertRaisesRegex(SystemExit, said):
                self.run_tool(*args)

    def test_it_can_neither_merge_nor_approve(self):
        for name in ("merge", "approve", "merge-mr", "close"):
            with self.subTest(name), self.assertRaises(SystemExit), mock.patch("sys.stderr", io.StringIO()):
                self.run_tool(name, "portal", 7)

    def test_a_description_that_would_close_the_ticket_on_the_merge_is_not_sent(self):
        for text in ("Closes PROJ-12", "this fixes: PROJ-12.", "PROJ-12 #done"):
            with self.subTest(text), self.assertRaisesRegex(SystemExit, "can close the ticket when the MR merges"):
                self.run_tool("describe-mr", "portal", 7, text=text)
        self.assertEqual(self.sent, [])
        self.run_tool("describe-mr", "portal", 7, text="For PROJ-12. It closes the file, and see PROJ-13 #comment.")
        self.assertEqual(len(self.sent), 1)


class GitLabToolTest(ToolCase):
    kind, header = "gitlab", "PRIVATE-TOKEN"

    def routes(self):
        repo = r"/api/v4/projects/org/portal"
        mr = {
            "iid": 7,
            "state": "opened",
            "sha": "abc",
            "source_branch": "ai/P-1",
            "web_url": "https://x/7",
            "head_pipeline": {"id": 3},
        }
        return {
            ("GET", repo + "/merge_requests/7"): lambda m, q, b: mr,
            ("POST", repo + "/merge_requests"): self.keep(mr),
            ("PUT", repo + "/merge_requests/7"): self.keep(mr),
            ("POST", repo + "/merge_requests/7/notes"): self.keep({}),
            ("POST", repo + "/merge_requests/7/discussions/8/notes"): self.keep({}),
            ("GET", repo + "/pipelines/3/jobs"): lambda m, q, b: (
                [{"id": 5, "name": "test"}] if q["scope"] == "failed" else []
            ),
            ("GET", repo + "/jobs/5/trace"): lambda m, q, b: "it broke",
        }

    def test_an_mr_is_labelled_with_one_of_the_known_statuses(self):
        one = ("GET", "/api/v4/projects/org/portal/merge_requests/7")
        before = self.service.routes[one]
        self.service.routes[one] = lambda *asked: {**before(*asked), "labels": ["ai-task::failed"]}
        self.assertEqual(self.run_tool("mark-mr", "portal", 7, "passed"), "portal MR 7: passed\n")
        self.assertEqual(self.sent[-1][1], {"add_labels": "ai-task::passed", "remove_labels": "ai-task::failed"})
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self.run_tool("mark-mr", "portal", 7, "merged")

    def test_it_opens_describes_replies_and_reads_failed_logs(self):
        base = "/api/v4/projects/org/portal/merge_requests"
        self.assertEqual(
            self.open_describe_and_reply(),
            [
                (base, {"source_branch": "ai/P-1", "target_branch": "main", "title": "Fix", "description": "Body"}),
                (f"{base}/7", {"description": "New body"}),
                (f"{base}/7/notes", {"body": "[factory] done"}),
                (f"{base}/7/discussions/8/notes", {"body": "[factory] renamed"}),
            ],
        )
        self.assertEqual(self.run_tool("log", "portal", 7), "--- test, its last 200 lines\nit broke\n")


class BitbucketToolTest(ToolCase):
    kind, tickets = "bitbucket", 'kind = "jira"\nurl = "http://127.0.0.1:1"'

    def routes(self):
        repo = r"/rest/api/latest/projects/org/repos/portal/pull-requests"
        pr = {
            "id": 7,
            "state": "OPEN",
            "version": 4,
            "title": "Fix",
            "links": {"self": [{"href": "https://x/7"}]},
            "fromRef": {"displayId": "ai/P-1", "latestCommit": "abc"},
            "reviewers": [{"user": {"name": "ann", "id": 1}, "approved": True}],
        }
        return {
            ("GET", repo + "/7"): lambda m, q, b: pr,
            ("POST", repo): self.keep(pr),
            ("PUT", repo + "/7"): self.keep(pr),
            ("POST", repo + "/7/comments"): self.keep({}),
            ("GET", "/rest/build-status/latest/commits/abc"): lambda m, q, b: {
                "isLastPage": True,
                "values": [{"key": "a", "state": "SUCCESSFUL"}, {"key": "b", "state": "FAILED", "url": "https://ci/2"}],
            },
        }

    def test_it_opens_describes_replies_and_links_failed_builds(self):
        home = {"slug": "portal", "project": {"key": "org"}}
        base = "/rest/api/latest/projects/org/repos/portal/pull-requests"
        self.assertEqual(
            self.open_describe_and_reply(),
            [
                (
                    base,
                    {
                        "title": "Fix",
                        "description": "Body",
                        "fromRef": {"id": "refs/heads/ai/P-1", "repository": home},
                        "toRef": {"id": "refs/heads/main", "repository": home},
                    },
                ),
                (
                    f"{base}/7",
                    {"version": 4, "title": "Fix", "description": "New body", "reviewers": [{"user": {"name": "ann"}}]},
                ),
                (f"{base}/7/comments", {"text": "[factory] done"}),
                (f"{base}/7/comments", {"text": "[factory] renamed", "parent": {"id": 8}}),
            ],
        )
        self.assertEqual(self.run_tool("log", "portal", 7), "--- b, its last 200 lines\nhttps://ci/2\n")


class SimulatorToolTest(unittest.TestCase):
    def test_labels_and_tickets_work_on_the_simulators_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "tracker.json"
            path.write_text(json.dumps({"tickets": {"A-1": {"repo": "portal", "labels": ["ai-ready"]}}}))
            config = Path(tmp) / "factory.toml"
            config.write_text(f'[tickets]\nkind = "file"\npath = "{path}"\n')
            out = io.StringIO()
            with redirect_stdout(out):
                tool.main(["--config", str(config), "label", "A-1", "--add", "ai-claimed", "--remove", "ai-ready"])
                with self.assertRaisesRegex(SystemExit, "put it on the ticket's MRs"):
                    tool.main(["--config", str(config), "label", "A-1", "--add", "ai-task::passed"])
            self.assertEqual(out.getvalue(), "A-1: ai-claimed\n")


if __name__ == "__main__":
    unittest.main()
