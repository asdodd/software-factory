import json
import tempfile
import unittest
from pathlib import Path

from factory import new_ticket
from factory.board_input import parse
from factory.tracker import READY, FileTracker, Scope, ServiceError

ASKED = {"title": " Sort  the table ", "text": "By any column.", "repo": "portal"}


class NewTicketTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "tracker.json"
        path.write_text(json.dumps({"tickets": {}}))
        self.tracker = FileTracker(path)
        self.scope = Scope("mine", "alex", frozenset({"SIM"}), frozenset({"portal"}))
        self.claimed = []

    def make(self, **more):
        return new_ticket.make({**ASKED, **more}, self.tracker, self.scope, self.claimed.append)

    def test_the_factory_would_take_it(self):
        self.assertEqual(self.make(), "Made SIM-1. It is in Up Next.")
        ticket = self.tracker.get("SIM-1")
        self.assertTrue(self.scope.admits(ticket))
        self.assertIn(READY, ticket.labels)
        self.assertEqual((ticket.title, self.claimed), ("Sort the table", []))

    def test_the_agent_decides_when_no_repo_is_chosen(self):
        self.make()
        self.make(repo="")
        self.assertEqual([self.tracker.get(key).repos for key in ("SIM-1", "SIM-2")], [("portal",), ()])
        self.assertTrue(self.scope.admits(self.tracker.get("SIM-2")))

    def test_its_computer_is_on_it_before_it_is_ready(self):
        added, add = [], self.tracker.add_label
        self.tracker.add_label = lambda key, label: (added.append(label), add(key, label))
        self.assertEqual(self.make(on=" Studio "), "Made SIM-1. It waits for the computer studio.")
        self.assertEqual(added, ["ai-on:studio", READY])
        self.assertFalse(self.scope.admits(self.tracker.get("SIM-1")))

    def test_it_is_claimed_when_asked(self):
        self.assertEqual(self.make(claim=True), "Made SIM-1 and claimed it.")
        self.assertEqual(self.claimed, ["SIM-1"])

    def test_what_the_factory_could_not_take_is_not_made(self):
        for wrong in ({"repo": "other"}, {"title": " "}, {"text": ""}, {"title": "x" * 121}, {"on": "a, b"}):
            with self.subTest(wrong), self.assertRaises(SystemExit):
                self.make(**wrong)
        self.assertEqual(self.tracker.ready(self.scope), [])

    def test_a_ticket_that_was_made_is_named_when_the_rest_fails(self):
        def full(key):
            raise SystemExit("5 of 5 are claimed")

        said = new_ticket.make({**ASKED, "claim": True}, self.tracker, self.scope, full)
        self.assertEqual(said, "Made SIM-1. But it isn't claimed yet: 5 of 5 are claimed")

        self.tracker.assign = lambda key, user: (_ for _ in ()).throw(ServiceError("no answer", "", "GitHub"))
        self.assertIn("Made SIM-2. But it isn't ready yet", self.make())

    def test_the_board_sends_it_as_one_command(self):
        line = "new " + json.dumps(ASKED)
        self.assertEqual(parse(line), ["new", json.dumps(ASKED)])
        self.assertIsNone(parse("new things to do"))


if __name__ == "__main__":
    unittest.main()
