"""The full context's and the finished list's HTML: what is in them, and that nothing from outside becomes markup."""

import json
import re
from unittest import mock

from factory import board, board_views, inbox, store
from tests.test_board import NOW
from tests.test_latest import CHAT, REVIEW, LatestCase, entry


class ContextTest(LatestCase):
    def context(self, key="A-1"):
        with mock.patch.object(board, "logs_dir", lambda: self.logs):
            return board._context(self.src, key, NOW)

    def test_it_holds_the_plan_the_links_and_the_whole_conversation_in_order(self):
        self.track("A-1", waiting="plan approval", sessions={"work": CHAT, "review": REVIEW})
        (self.dir / "tickets" / "A-1" / "SPEC.md").write_text("Use <script>")
        (self.state / "watch").mkdir(exist_ok=True)
        (self.state / "watch" / "A-1.json").write_text(json.dumps({
            "url": "https://jira.example/A-1", "title": "Fix",
            "mrs": {"portal MR 1": {"url": "https://gitlab.example/1", "state": "open"}}}))
        self.log(CHAT, entry("Factory wake for A-1", NOW - 90, "user"), entry("x" * 500, NOW - 80),
                 entry("ls", NOW - 75, block="tool_use"), entry("<b>go</b> on", NOW - 10, "user"))
        self.log(REVIEW, entry("One finding.", NOW - 40))
        page = self.context()
        places = [page.index(part) for part in (
            'data-approve="yes" data-closed=""', "https://jira.example/A-1", "https://gitlab.example/1",
            "Use &lt;script&gt;", 'data-who="Factory"', "x" * 500, 'data-who="Reviewer"', 'data-who="You"',
            "&lt;b&gt;go&lt;/b&gt; on")]
        self.assertEqual(places, sorted(places))
        self.assertEqual(page.count('class="turn"'), 4)

    def test_a_reply_shows_at_once_as_not_read_yet(self):
        self.track("A-1", sessions={"work": CHAT})
        self.log(CHAT, entry("Which one?", NOW - 40))
        inbox.enqueue(self.state, "A-1", "prompt", "The <second>", from_person=True)
        page = self.context()
        self.assertLess(page.index("Which one?"), page.index('data-who="You, not read yet"'))
        self.assertIn("<pre>The &lt;second&gt;</pre>", page)

    def test_a_persons_own_conversation_takes_no_messages_here(self):
        self.track("A-1", driver="person", chat=CHAT)
        self.log(CHAT, entry("hello"))
        page = self.context()
        self.assertIn('data-approve="" data-closed="You are driving.', page)
        self.assertIn("hello", page)

    def test_a_ticket_that_is_not_tracked_has_none(self):
        self.assertIsNone(self.context("A-9"))


class ReadyTest(LatestCase):
    def test_each_ready_ticket_can_be_claimed_and_a_claimed_one_is_gone(self):
        self.track("A-1")
        (self.state / "up-next.json").write_text(json.dumps({"auto": False, "tickets": [
            {"key": "A-1", "title": "Claimed since", "priority": "High"},
            {"key": "A-2", "title": "<i>", "priority": "Low", "rank": 3, "status": "To Do", "created": NOW,
             "url": "https://jira.example/A-2", "repos": ["portal", "search"]},
            {"key": "A-3", "title": "From an older pass", "priority": ""}]}))
        page = board_views.ready_html(board._ready(self.src)["tickets"], NOW, {"A-2": "Jira <did> not answer"})
        self.assertEqual(re.findall(r'data-claim="(.*?)"', page), ["A-2", "A-3"])
        for part in ('data-rank="3" data-repo="portal|search"',
                     "&lt;i&gt;<p class=\"problem\">Jira &lt;did&gt; not answer</p>", "To Do",
                     'href="https://jira.example/A-2"'):
            self.assertIn(part, page)


class FinishedTest(LatestCase):
    def test_the_newest_is_first_and_a_broken_file_is_passed_over(self):
        task = {"reason": "merged and closed", "title": "<i>", "url": "javascript:alert(1)", "repos": ["portal"],
                "mrs": {"portal MR 1": "https://gitlab.example/1"}}
        for folder, key, more in (("done", "A-1", {"at": 5}), ("done", "A-2", {"at": 9, "reason": "closed"}),
                                  ("cleanup", "A-2", {"at": 9, "reason": "closed"}), ("cleanup", "A-3", {"at": 7})):
            (self.state / folder).mkdir(parents=True, exist_ok=True)
            (self.state / folder / f"{key}.json").write_text(json.dumps({**task, **more}))
        (self.state / "done" / "A-4.json").write_text("{ half")
        found = store.finished(self.state)
        self.assertEqual([(t["key"], t["reason"]) for t in found],
                         [("A-2", "closed"), ("A-3", "merged and closed"), ("A-1", "merged and closed")])
        page = board_views.finished_html(found)
        self.assertIn("&lt;i&gt;", page)
        self.assertNotIn("javascript", page)
        self.assertEqual(page.count('href="https://gitlab.example/1"'), 3)
        self.assertEqual(re.findall(r'data-result="(.*?)"', page), ["Closed Without Merge", "Merged", "Merged"])
