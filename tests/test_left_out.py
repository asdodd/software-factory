import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from factory import extra_left_out
from factory.board_tab import Source
from factory.claims import Claims
from factory.reports import Reports
from factory.shared import Shared
from factory.tracker import READY, FileTracker, Scope


class LeftOutTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def ticket(self, **more):
        return {"repo": "portal", "title": "A <title>", "labels": [READY], "assignee": "alex", "text": "", **more}

    def why(self, mode="mine", **more):
        path = self.root / "tracker.json"
        path.write_text(json.dumps({"tickets": {"SIM-1": self.ticket(**more)}}))
        tracker = FileTracker(path)
        listed = tracker.ready(Scope(mode, "alex", frozenset({"SIM"}), frozenset({"portal"})))
        self.tracker = tracker
        return [why for _, why in tracker.left_out], len(listed)

    def test_each_thing_a_ticket_can_lack(self):
        self.assertEqual(self.why(), ([], 1))
        self.assertEqual(self.why(assignee=None), (["It is assigned to nobody."], 0))
        self.assertEqual(self.why(repo="search"), (["search is not one of the repos in [scope]."], 0))
        self.assertEqual(self.why(repo=None, repos=[]), ([], 1))

    def test_a_ticket_for_another_computer_says_which(self):
        for labels, names, only, why, *own in (
            ([], [], False, ""),
            (["ai-on:studio"], ["Studio", "docker"], False, ""),
            (["ai-on:Docker", "ai-on:studio"], ["docker"], True, ""),
            (["ai-on:studio"], [], False, "It is for the computer studio. This one has no name"),
            (["ai-on:studio"], ["laptop"], False, "It is for the computer studio. This one is laptop"),
            ([], ["docker"], True, "It names no computer"),
            (["ai-on:10.0.1.25"], [], False, "", "10.0.1.25"),
            (["ai-on:docker"], ["docker"], False, "", "10.0.1.25"),
        ):
            with self.subTest(labels=labels, names=names, only=only):
                path = self.root / "tracker.json"
                path.write_text(json.dumps({"tickets": {"SIM-1": self.ticket(labels=[READY, *labels])}}))
                asked = {"user": "alex", "projects": ["SIM"], "repos": ["portal"], "computers": names}
                tracker = FileTracker(path)
                listed = tracker.ready(Scope.from_config({**asked, "only_named": only}, *own))
                self.assertEqual(len(listed), 0 if why else 1)
                self.assertIn(why, "".join(said for _, said in tracker.left_out))

    def test_what_a_person_cannot_or_need_not_fix_is_not_said(self):
        self.assertEqual(self.why(assignee="sam"), ([], 0))
        self.assertEqual(self.why(assignee=None, labels=[]), ([], 0))
        self.assertEqual(self.why(mode="mine+unassigned", assignee=None), ([], 1))

    def test_the_board_shows_what_the_supervisor_saved(self):
        self.why(assignee=None)
        claims = mock.create_autospec(Claims, instance=True, up_next=[], auto_claim=False, held_back={})
        Reports(Shared(self.tracker, self.root, None, None), claims).save_up_next(time.time())
        page = extra_left_out._left_out(Source("", self.root, self.root, self.root), time.time())
        self.assertIn("A &lt;title&gt;", page)
        self.assertIn("It is assigned to nobody.", page)

    def test_the_page_says_nothing_when_all_are_listed(self):
        self.assertEqual(extra_left_out._left_out(Source("", self.root, self.root, self.root), 0), "")


if __name__ == "__main__":
    unittest.main()
