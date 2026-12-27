"""The factory posts what a review wrote in REVIEW.md, once, on the MR and line it names."""

import os
import re
import shlex
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from factory import review_posts
from factory.agent import DEFAULT_AGENT, for_role
from factory.board import Sources, cards
from factory.remote import Rejected, Rest, patch_lines
from factory.store import Halt, read_record, update_record, write_halt, write_record, write_watch
from factory.tracker import CLAIMED, FileTracker, ServiceError
from factory.verdict import read_verdict
from factory.workspaces import clones, git, review_note
from tests.test_supervisor import ME, SupervisorCase, scope
from tests.test_trackers import FakeService

CLONE = "/kit/worktrees/A-1/portal"
PATCH = "@@ -1,3 +1,4 @@\n one\n-two\n+2\n+3\n four"


def finding(repo, line, issue, **more):
    return {
        "severity": "blocking",
        "repo": repo,
        "branch": "ai/A-1",
        "commit": "abc1234",
        "file": "app.py",
        "line": line,
        "issue": issue,
        "fix": "Fix it.",
        **more,
    }


class ReviewCase(SupervisorCase):
    def setUp(self):
        super().setUp()
        mrs = [
            {"repo": repo, "number": n, "sha": "abc1234def", "diff": {"app.py": [2, 3]}}
            for n, repo in enumerate(("portal", "billing"), 1)
        ]
        self.write_tickets({"A-1": {"repos": ["portal", "billing"], "labels": [CLAIMED], "assignee": ME, "mrs": mrs}})
        write_record(
            self.sv.state,
            "A-1",
            {"key": "A-1", "repos": ["portal", "billing"], "started": 1, "heartbeat": time.time(), "last_wake": 1},
        )

    def review(self, *findings, major=True, **more):
        read = [{"repo": repo, "commit": "abc1234"} for repo in ("portal", "billing")]
        verdict = "changes_needed" if major else "approve"
        block = {"verdict": verdict, "reviewed": read, "findings": list(findings), **more}
        update_record(
            self.sv.state, "A-1", lambda r: r.update(review=review_posts.queued(block, major, bool(findings)))
        )

    def on(self, repo):
        mr = next(m for m in self.tickets()["A-1"]["mrs"] if m["repo"] == repo)
        return [(c["where"], c["text"]) for c in mr.get("comments", [])]

    def record(self):
        return read_record(self.sv.state, "A-1")


class PostTest(ReviewCase):
    def test_each_finding_goes_on_its_own_mr_and_line_and_the_rest_in_that_mrs_summary(self):
        self.review(
            finding("portal", 2, "Portal breaks."),
            finding("billing", 3, "Billing breaks."),
            finding("billing", 40, "Far away."),
            finding("portal", 3, "Pushed since.", commit="0000000"),
            unchecked="The browser checks.",
        )
        self.sv.post_reviews()
        inline, summary = self.on("portal")
        self.assertEqual(inline, ("app.py:2", "[factory review] blocking: Portal breaks.\nFix: Fix it."))
        self.assertEqual(summary[0], "")
        self.assertTrue(summary[1].startswith("[factory review] Changes needed at abc1234: 2 blocking, 0 minor."))
        self.assertIn("Not checked: The browser checks.", summary[1])
        self.assertIn("`app.py:3` blocking: Pushed since.", summary[1])
        self.assertNotIn("Billing", str(self.on("portal")))
        inline, summary = self.on("billing")
        self.assertEqual(inline[0], "app.py:3")
        self.assertIn("`app.py:40` blocking: Far away.", summary[1])
        self.assertNotIn("review", self.record())
        self.assertNotIn("unposted", self.record())

    def test_a_finding_that_names_no_mr_is_posted_once(self):
        self.review(finding("", 2, "Somewhere."))
        self.sv.post_reviews()
        self.assertEqual(str(self.on("portal") + self.on("billing")).count("Somewhere."), 1)

    def test_a_review_with_no_findings_is_one_line_on_each_mr(self):
        self.review(major=False)
        self.sv.post_reviews()
        for repo in ("portal", "billing"):
            self.assertEqual(self.on(repo), [("", "[factory review] Approved at abc1234: no findings.")])

    def test_a_restart_between_two_posts_leaves_nothing_twice_and_nothing_missing(self):
        self.review(finding("portal", 2, "First."), finding("portal", 3, "Second."))
        real, sent = FileTracker.note_line, []

        def dies(tracker, *args):
            if sent:
                raise KeyboardInterrupt
            sent.append(1)
            real(tracker, *args)

        with mock.patch.object(FileTracker, "note_line", dies), self.assertRaises(KeyboardInterrupt):
            self.sv.post_reviews()
        self.assertEqual(len(self.on("portal")), 1)
        self.make(scope()).post_reviews()
        self.assertEqual([where for where, _ in self.on("portal")], ["app.py:2", "app.py:3", ""])
        self.assertEqual(len(self.on("billing")), 1)
        self.assertNotIn("review", self.record())

    def test_a_service_that_does_not_answer_is_asked_again(self):
        self.review(finding("portal", 2, "First."))
        silent = ServiceError("GitHub did not answer", service="GitHub")
        with mock.patch.object(FileTracker, "note_line", side_effect=silent):
            self.sv.post_reviews()
        self.assertEqual(self.record()["review"]["why"], "GitHub did not answer")
        self.assertNotIn("unposted", self.record())
        self.sv.post_reviews()
        self.assertEqual(len(self.on("portal")), 2)

    def test_a_halted_ticket_waits(self):
        self.review(finding("portal", 2, "First."))
        write_halt(self.sv.control, Halt(all=True))
        self.sv.post_reviews()
        self.assertEqual(self.on("portal"), [])
        self.assertIn("review", self.record())


class RefusedTest(ReviewCase):
    def looked_at(self):
        """CI has passed and nothing waits for the agent, which is when a ticket is called ready."""
        update_record(
            self.sv.state, "A-1", lambda r: r.update(waiting="MR review", ci="passed", mrs="open", conflict=False)
        )
        self.sv.apply(self.sv.plan())

    def card(self):
        write_watch(self.sv.state, "A-1", {"mrs": {"portal MR 1": {"state": "open", "ci": "passed"}}, "polled": 1})
        src = Sources(self.sv.state, self.sv.control, self.sv.tickets_dir, 900, 3, 5, 2)
        return next(card for card in cards(src, time.time()) if card.key == "A-1")

    def ticket_said(self):
        return [c["text"] for c in self.tickets()["A-1"].get("comments", [])]

    def refused(self, why):
        self.assertEqual(self.record()["unposted"], {"portal MR 1": why})
        self.assertEqual(self.on("portal"), [])
        self.assertEqual(len(self.on("billing")), 1)
        said = f"[factory] The review of portal MR 1 wasn't posted: {why}. Read it in tickets/A-1/REVIEW.md."
        self.assertEqual(self.ticket_said(), [said])
        self.looked_at()
        self.assertEqual(self.record()["asked"], "unposted")
        self.assertEqual(self.ticket_said(), [said])
        self.assertEqual(self.tickets()["A-1"]["mrs"][0]["labels"], ["ai-task::needs-attention"])
        self.assertIn(f"The review of portal MR 1 wasn't posted: {why}", self.card().note)

    def test_a_text_the_guard_would_refuse_is_neither_posted_nor_quoted(self):
        self.review(finding("portal", 2, f"Prints the {review_posts.MARK} key."), finding("portal", 3, "Harmless."))
        self.sv.post_reviews()
        self.refused(review_posts.BY_GUARD)
        self.assertNotIn(review_posts.MARK, str(self.ticket_said()).lower())

    def test_a_post_the_code_host_refuses_is_said_on_the_card_and_the_ticket(self):
        self.review(finding("portal", 2, "First."))
        no = Rejected("GitHub refused the request (HTTP 422)", service="GitHub")
        with mock.patch.object(FileTracker, "note_line", side_effect=no):
            self.sv.post_reviews()
        self.refused("GitHub refused the request (HTTP 422)")

    def test_a_ticket_is_not_called_ready_before_its_review_is_posted(self):
        self.review(finding("portal", 2, "First."))
        self.looked_at()
        self.assertNotIn("asked", self.record())
        self.assertIn("The review isn't posted yet", self.card().note)
        self.sv.post_reviews()
        self.looked_at()
        self.assertEqual(self.record()["asked"], "ready")

    def test_a_review_without_the_block_is_not_posted_when_it_has_findings(self):
        verdict = read_verdict("Verdict: changes_needed\n- blocking: it breaks")
        update_record(
            self.sv.state,
            "A-1",
            lambda r: r.update(review=review_posts.queued(verdict.block, verdict.major, verdict.findings)),
        )
        self.sv.post_reviews()
        self.assertEqual(set(self.record()["unposted"].values()), {review_posts.NO_BLOCK})


class CoverageTest(ReviewCase):
    looked_at = RefusedTest.looked_at
    card = RefusedTest.card
    ticket_said = RefusedTest.ticket_said

    def assert_not_approved(self):
        self.sv.post_reviews()
        self.assertEqual(
            self.on("portal"), [("", "[factory review] Not approved: the review didn't cover this MR at abc1234.")]
        )
        self.looked_at()
        self.assertEqual(self.record()["asked"], "uncovered")
        self.assertEqual(self.tickets()["A-1"]["mrs"][0]["labels"], ["ai-task::needs-attention"])
        self.assertIn("The review didn't cover", self.ticket_said()[-1])
        self.assertIn("The review didn't cover", self.card().note)

    def test_an_approval_that_names_no_commit_is_no_approval(self):
        self.review(major=False, reviewed=[])
        self.assert_not_approved()

    def test_an_approval_of_an_older_commit_is_no_approval(self):
        self.review(major=False, reviewed=[{"repo": "portal", "commit": "0000000"}, {"repo": "billing", "commit": ""}])
        self.assert_not_approved()

    def test_a_reviewer_that_could_not_read_the_diff_approves_nothing(self):
        self.review(major=False, verdict="not_reviewed")
        self.assert_not_approved()

    def test_an_mr_the_review_covered_is_still_approved_beside_one_it_did_not(self):
        self.review(major=False, reviewed=[{"repo": "billing", "commit": "abc1234def"}])
        self.sv.post_reviews()
        self.assertEqual(self.on("billing"), [("", "[factory review] Approved at abc1234: no findings.")])
        self.assertEqual(self.record()["uncovered"], ["portal MR 1"])


def allows(command, clones):
    parts = for_role(DEFAULT_AGENT, "first", "review", Path("/kit/tickets/A-1"), clones)["first"]

    def matches(flag):
        for rule in re.findall(r"Bash\(([^)]*)\)", parts[parts.index(flag) + 1]):
            pattern = re.escape(rule).replace(r"\ \*", r"( .*)?") if rule.endswith(" *") else re.escape(rule)
            if re.fullmatch(pattern.replace(r"\*", ".*"), command):
                return True
        return False

    return matches("--allowedTools") and not matches("--disallowedTools")


class CommandsTest(unittest.TestCase):
    """Claude Code's Bash rules: `*` is any text, a last ` *` may be left out, and a denial wins."""

    def test_every_git_command_the_skill_and_the_prompt_name_is_allowed(self):
        skill = (Path(__file__).parent.parent / ".claude/skills/review/SKILL.md").read_text()
        named = re.findall(r"`(git [^`]*)`", skill + DEFAULT_AGENT["review_prompt"])
        self.assertGreaterEqual(len(named), 8)
        for command in named:
            with self.subTest(command):
                self.assertTrue(allows(command.replace("<clone>", CLONE), [Path(CLONE)]))

    def test_a_push_a_commit_a_comment_and_a_write_are_refused(self):
        clone = f"git -C {CLONE}"
        for command in (
            "git push origin ai/A-1",
            f"{clone} push",
            "git commit -m x",
            f"{clone} commit -m diff",
            "gh pr comment 1 --body x",
            "glab mr note 1 -m x",
            "python3 -B -m factory.tool comment A-1 --file x",
            f"{clone} diff --output=app.py",
            "git log --output=app.py",
            f"{clone} grep -Ovim x",
            f"{clone} grep --open-files-in-pager=vim x",
            f"{clone} branch -D main",
            f"{clone} grep --open=vim x",
            f"{clone} tag -f status",
            f"{clone} tag -f diff",
            f"{clone} -c core.fsmonitor=x status",
            "git -C /kit status",
        ):
            with self.subTest(command):
                self.assertFalse(allows(command, [Path(CLONE)]))


class NoteTest(unittest.TestCase):
    def test_the_prompt_names_each_clone_its_target_and_the_command_that_reads_its_diff(self):
        with tempfile.TemporaryDirectory() as folder:
            clone = Path(folder) / "my kit" / "worktrees" / "A-1" / "portal"
            clone.mkdir(parents=True)
            git("init", "-q", clone)
            git("-C", clone, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/trunk")
            command = f"git -C {shlex.quote(str(clone))} diff origin/trunk...HEAD"
            self.assertIn(f"`{command}`", review_note(Path(folder) / "my kit", "A-1", {}))
            self.assertTrue(allows(command, clones(Path(folder) / "my kit", "A-1")))
            self.assertIn("target branch is dev", review_note(Path(folder) / "my kit", "A-1", {"portal": "dev"}))


class ReviewerTest(unittest.TestCase):
    def test_a_review_run_may_edit_only_the_tickets_folder_and_may_not_push_or_post(self):
        for name in ("first", "resume"):
            parts = for_role(DEFAULT_AGENT, name, "review", Path("/kit/tickets/A-1"))[name]
            allowed = parts[parts.index("--allowedTools") + 1].split(",")
            denied = parts[parts.index("--disallowedTools") + 1].split(",")
            self.assertIn("Edit(//kit/tickets/A-1/**)", allowed)
            self.assertFalse({"Bash", "Edit", "Write"} & set(allowed))
            self.assertLessEqual({"Bash(git push *)", "Bash(gh *)", "Agent"}, set(denied))
            self.assertEqual(for_role(DEFAULT_AGENT, name, "work", Path("/kit"))[name], DEFAULT_AGENT[name])

    def test_a_command_without_those_flags_is_left_as_it_is(self):
        agent = {**DEFAULT_AGENT, "first": [sys.executable, "{prompt}"]}
        self.assertEqual(for_role(agent, "first", "review", Path("/k"))["first"], [sys.executable, "{prompt}"])


class HostTest(unittest.TestCase):
    def test_a_diff_gives_each_shown_line_its_old_one(self):
        self.assertEqual(patch_lines(PATCH), {1: 1, 2: None, 3: None, 4: 3})

    def serve(self, routes, header="Authorization"):
        self.sent = []

        def keep(match, query, body):
            self.sent.append((match[0], body))
            return {}

        service = FakeService({**{("POST", path): keep for path in routes.pop("posts")}, **routes}, header)
        self.addCleanup(service.close)
        patch = mock.patch.dict(os.environ, {"T": "x"})
        patch.start()
        self.addCleanup(patch.stop)
        return Rest(service.url, "T", header)

    def mr(self):
        from factory.tracker import MergeRequest

        return MergeRequest("portal", 7, "open", "head")

    def test_github(self):
        from factory.github import GitHubCode

        pull = "/repos/web/portal/pulls/7"
        api = self.serve({
            "posts": [f"{pull}/comments"],
            ("GET", "/repos/web/portal/issues/7/comments"): lambda m, q, b: [{"body": "hello"}],
            ("GET", f"{pull}/comments"): lambda m, q, b: [
                {"path": "a.py", "line": None, "original_line": 4, "body": "x"}
            ],
            ("GET", f"{pull}/files"): lambda m, q, b: [{"filename": "a.py", "patch": PATCH}, {"filename": "big"}],
        })
        host = GitHubCode(api, {"portal": "web/portal"})
        self.assertEqual(host.said(self.mr()), [("", "hello"), ("a.py:4", "x")])
        self.assertEqual(host.diff(self.mr()), {"a.py": patch_lines(PATCH), "big": {}})
        host.note_line(self.mr(), "t", "a.py", 2, None)
        self.assertEqual(
            self.sent[0][1], {"body": "t", "commit_id": "head", "path": "a.py", "line": 2, "side": "RIGHT"}
        )

    def test_gitlab(self):
        from factory.gitlab import GitLabCode

        mr = "/api/v4/projects/web/portal/merge_requests/7"
        refs = {"base_sha": "b", "head_sha": "h", "start_sha": "s"}
        api = self.serve({
            "posts": [f"{mr}/discussions"],
            ("GET", mr): lambda m, q, b: {"diff_refs": refs},
            ("GET", f"{mr}/diffs"): lambda m, q, b: [{"new_path": "a.py", "old_path": "was.py", "diff": PATCH}],
            ("GET", f"{mr}/discussions"): lambda m, q, b: [
                {"notes": [{"body": "x", "position": {"new_path": "a.py", "new_line": 4}}, {"body": "y"}]}
            ],
        })
        host = GitLabCode(api, {"portal": "web/portal"})
        self.assertEqual(host.said(self.mr()), [("a.py:4", "x"), ("", "y")])
        self.assertEqual(host.diff(self.mr())["a.py"], patch_lines(PATCH))
        host.note_line(self.mr(), "t", "a.py", 4, 3)
        position = self.sent[0][1]["position"]
        self.assertEqual(
            (position["old_path"], position["new_line"], position["old_line"], position["head_sha"]),
            ("was.py", 4, 3, "h"),
        )

    def test_bitbucket_data_center(self):
        from factory.bitbucket import BitbucketCode

        pull = "/rest/api/latest/projects/WEB/repos/portal/pull-requests/7"
        lines = [{"source": 1, "destination": 1}]
        added = [{"source": 2, "destination": 2}]
        diff = {
            "diffs": [{
                "destination": {"toString": "a.py"},
                "hunks": [{"segments": [{"type": "CONTEXT", "lines": lines}, {"type": "ADDED", "lines": added}]}],
            }]
        }
        comment = {"text": "x", "anchor": {"path": "a.py", "line": 2}}
        api = self.serve({
            "posts": [f"{pull}/comments"],
            ("GET", f"{pull}/diff"): lambda m, q, b: diff,
            ("GET", f"{pull}/activities"): lambda m, q, b: {
                "values": [{"action": "COMMENTED", "comment": comment}],
                "isLastPage": True,
            },
        })
        host = BitbucketCode(api, {"portal": "WEB/portal"})
        self.assertEqual(host.said(self.mr()), [("a.py:2", "x")])
        self.assertEqual(host.diff(self.mr()), {"a.py": {1: 1, 2: None}})
        host.note_line(self.mr(), "t", "a.py", 2, None)
        self.assertEqual(self.sent[0][1]["anchor"]["lineType"], "ADDED")

    def test_bitbucket_cloud(self):
        from factory.bitbucket import BitbucketCloudCode

        pull = "/repositories/web/portal/pullrequests/7"
        text = f"diff --git a/a.py b/a.py\n--- a/a.py\n+++ b/a.py\n{PATCH}\n"
        api = self.serve({
            "posts": [f"{pull}/comments"],
            ("GET", pull): lambda m, q, b: {
                "source": {"commit": {"hash": "s"}},
                "destination": {"commit": {"hash": "d"}},
            },
            ("GET", "/repositories/web/portal/diff/s..d"): lambda m, q, b: text,
            ("GET", f"{pull}/comments"): lambda m, q, b: {
                "values": [{"content": {"raw": "x"}, "inline": {"path": "a.py", "to": 2}}]
            },
        })
        host = BitbucketCloudCode(api, {"portal": "web/portal"})
        self.assertEqual(host.said(self.mr()), [("a.py:2", "x")])
        self.assertEqual(host.diff(self.mr()), {"a.py": patch_lines(PATCH)})
        host.note_line(self.mr(), "t", "a.py", 2, None)
        self.assertEqual(self.sent[0][1]["inline"], {"path": "a.py", "to": 2})


if __name__ == "__main__":
    unittest.main()
