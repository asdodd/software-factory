"""The full context's and the finished list's HTML: what is in them, and that nothing from outside becomes markup."""

import json
import re
from datetime import datetime
from unittest import mock

from factory import board, board_views, inbox, store
from factory.agent import DEFAULT_AGENT
from factory.driver import hold_awake
from tests.test_board import NOW
from tests.test_latest import CHAT, REVIEW, LatestCase, entry


class ContextTest(LatestCase):
    def context(self, key="A-1"):
        with mock.patch.object(board, "logs_dir", lambda: self.logs):
            return board._context(self.src, key, NOW)

    def test_it_holds_the_plan_the_links_and_the_whole_conversation_in_order(self):
        self.track("A-1", waiting="plan approval", sessions={"work": CHAT, "review": REVIEW})
        (self.dir / "tickets" / "A-1" / "SPEC.md").write_text(
            "# Fix <it>\n\n- one\n#hash, not a heading\n```sh\n# kept\n```\nUse <script>"
        )
        (self.state / "watch").mkdir(exist_ok=True)
        (self.state / "watch" / "A-1.json").write_text(
            json.dumps({
                "url": "https://jira.example/A-1",
                "title": "Fix",
                "mrs": {"portal MR 1": {"url": "https://gitlab.example/1", "state": "open"}},
            })
        )
        self.log(
            CHAT,
            entry("Factory wake for A-1", NOW - 90, "user"),
            entry("x" * 500, NOW - 80),
            entry("ls", NOW - 75, block="tool_use"),
            entry("<b>go</b> on", NOW - 10, "user"),
        )
        self.log(REVIEW, entry("One finding.", NOW - 40))
        page = self.context()
        places = [
            page.index(part)
            for part in (
                'data-approve="yes" data-closed=""',
                "https://jira.example/A-1",
                "https://gitlab.example/1",
                '<div data-md="',
                "# Fix &lt;it&gt;",
                "- one",
                "#hash, not a heading",
                "# kept",
                "Use &lt;script&gt;",
                'data-who="Factory"',
                "x" * 500,
                'data-who="Reviewer"',
                'data-who="You"',
                "&lt;b&gt;go&lt;/b&gt; on",
            )
        ]
        self.assertEqual(places, sorted(places))
        self.assertEqual(page.count('class="turn"'), 4)

    def test_what_the_factory_passed_on_shows_under_who_said_it(self):
        self.track("A-1", sessions={"work": CHAT, "review": REVIEW})
        events = [
            {"kind": "start", "author": "factory", "text": "Ticket claimed for you; start it."},
            {"kind": "user", "author": "me", "from_person": True, "text": "Use\n<b>"},
            {"kind": "mr_comment", "author": "You <x>", "from_person": False, "mr": "portal MR 1", "text": "Why?"},
            {"kind": "pipeline", "author": "?", "from_person": False, "mr": "portal MR 1", "text": "CI failed"},
        ]
        wake = DEFAULT_AGENT["prompt"].format(key="A-1", events="\n".join(map(json.dumps, events)))
        new = DEFAULT_AGENT["rebuild"].format(key="A-1")
        self.log(
            CHAT,
            entry(f"{new}\n\n{wake}", NOW - 90, "user"),
            entry("On it.", NOW - 80),
            entry("Done.", NOW - 70),
            entry("Factory wake for A-1.\n{broken", NOW - 60, "user"),
        )
        review = DEFAULT_AGENT["review_prompt"].format(key="A-1", events='{"kind": "review"}')
        self.log(REVIEW, entry(review, NOW - 50, "user"))
        turns = re.findall(
            r'<div class="turn" data-who="(.*?)">(<p>)?.*?<div data-md="(.*?)" data-breaks>', self.context(), re.S
        )
        self.assertEqual(
            turns,
            [
                ("Factory", "<p>", "Started the agent on this ticket."),
                ("You", "<p>", "Use\n&lt;b&gt;"),
                ("Comment by You &lt;x&gt;, on portal MR 1", "<p>", "Why?"),
                ("Factory", "<p>", "CI failed"),
                ("Agent", "<p>", "On it."),
                ("Agent", "", "Done."),
                ("Factory", "<p>", "Factory wake for A-1.\n{broken"),
                ("Factory", "<p>", "Asked the review agent to check the MR."),
            ],
        )
        self.assertEqual(self.context().count('class="day"'), 1)

    def test_a_reply_shows_at_once_as_not_read_yet(self):
        self.track("A-1", sessions={"work": CHAT})
        self.log(CHAT, entry("Which one?", NOW - 40))
        inbox.enqueue(self.state, "A-1", "prompt", "The <second>", at=NOW - 30, from_person=True)
        page = self.context()
        self.assertLess(page.index("Which one?"), page.index('data-who="You, not read yet"'))
        self.assertIn('data-md="The &lt;second&gt;"', page)

    def test_messages_are_in_the_order_they_were_sent_read_or_not(self):
        self.track("A-1", sessions={"work": CHAT})
        sent = datetime.fromtimestamp(NOW - 70).astimezone().isoformat()
        event = {"kind": "user", "from_person": True, "text": "Sent while it worked", "sent": sent}
        self.log(
            CHAT,
            entry("Reading.", NOW - 80),
            entry("Built it.", NOW - 60),
            entry(DEFAULT_AGENT["prompt"].format(key="A-1", events=json.dumps(event)), NOW - 50, "user"),
            entry("Goes on.", NOW - 30),
        )
        inbox.enqueue(self.state, "A-1", "user", "Not read", at=NOW - 40, from_person=True)
        said = re.findall(r'<div data-md="(.*?)" data-breaks>', self.context())
        self.assertEqual(said, ["Reading.", "Sent while it worked", "Built it.", "Not read", "Goes on."])

    def test_a_message_the_agent_is_working_on_counts_as_read(self):
        self.track("A-1", sessions={"work": CHAT})
        inbox.enqueue(self.state, "A-1", "user", "First", from_person=True)
        with hold_awake(self.state, "A-1", "work"):
            self.assertNotIn("not read yet", self.context())
            self.assertNotIn("your message", self.card("A-1").note)
            inbox.enqueue(self.state, "A-1", "user", "Second", from_person=True)
            self.assertRegex(self.context(), r'data-who="You, not read yet">.*data-md="Second"')
            self.assertIn("It gets your message when this run ends", self.card("A-1").note)
        with hold_awake(self.state, "A-1", "review"):
            self.assertIn("It gets your 2 messages when this run ends", self.card("A-1").note)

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
        (self.state / "up-next.json").write_text(
            json.dumps({
                "auto": False,
                "tickets": [
                    {"key": "A-1", "title": "Claimed since", "priority": "High"},
                    {
                        "key": "A-2",
                        "title": "<i>",
                        "priority": "Low",
                        "rank": 3,
                        "status": "To Do",
                        "created": NOW,
                        "url": "https://jira.example/A-2",
                        "repos": ["portal", "search"],
                    },
                    {"key": "A-3", "title": "From an older pass", "priority": ""},
                    {"key": "A-4", "title": "Later", "waits_for": ["A-2", "A-<b>"]},
                ],
            })
        )
        page = board_views.ready_html(board._ready(self.src)["tickets"], NOW, {"A-2": "Jira <did> not answer"})
        self.assertEqual(re.findall(r'data-claim="(.*?)"', page), ["A-2", "A-3", "A-4"])
        self.assertEqual(re.findall(r'data-claim="([^"]*)"[^>]* disabled>', page), ["A-4"])
        for part in (
            'data-rank="3" data-repo="portal|search"',
            '&lt;i&gt;<p class="problem">Jira &lt;did&gt; not answer</p>',
            "To Do",
            'href="https://jira.example/A-2"',
            '<p class="waits">Waits for A-2, A-&lt;b&gt;</p>',
        ):
            self.assertIn(part, page)


class FinishedTest(LatestCase):
    def test_the_newest_is_first_and_a_broken_file_is_passed_over(self):
        task = {
            "reason": "merged and closed",
            "title": "<i>",
            "url": "javascript:alert(1)",
            "repos": ["portal"],
            "mrs": {"portal MR 1": "https://gitlab.example/1"},
        }
        for folder, key, more in (
            ("done", "A-1", {"at": 5}),
            ("done", "A-2", {"at": 9, "reason": "closed"}),
            ("cleanup", "A-2", {"at": 9, "reason": "closed"}),
            ("cleanup", "A-3", {"at": 7}),
        ):
            (self.state / folder).mkdir(parents=True, exist_ok=True)
            (self.state / folder / f"{key}.json").write_text(json.dumps({**task, **more}))
        (self.state / "done" / "A-4.json").write_text("{ half")
        found = store.finished(self.state)
        self.assertEqual(
            [(t["key"], t["reason"]) for t in found],
            [("A-2", "closed"), ("A-3", "merged and closed"), ("A-1", "merged and closed")],
        )
        page = board_views.finished_html(found)
        self.assertIn("&lt;i&gt;", page)
        self.assertNotIn("javascript", page)
        self.assertEqual(page.count('href="https://gitlab.example/1"'), 3)
        self.assertEqual(re.findall(r'data-result="(.*?)"', page), ["Closed Without Merge", "Merged", "Merged"])
