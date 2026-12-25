import json
import tempfile
import unittest
from pathlib import Path

from factory import line_up, overnight
from factory.board_input import parse
from factory.claims import BY_PERSON, CLAIM, RELEASED, Claims
from factory.shared import Shared
from factory.store import Halt, line_up_path, write_halt
from factory.tracker import READY, FileTracker, Scope

NOW = 1_798_000_000


class LineUpTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root / "tracker.json"
        ticket = {"repo": "portal", "title": "A", "text": "", "labels": [READY], "assignee": "alex", "comments": []}
        self.save({f"SIM-{n}": ticket for n in (1, 2, 3)})
        scope = Scope("mine", "alex", frozenset({"SIM"}), frozenset({"portal"}))
        self.claims = Claims(Shared(FileTracker(self.path), self.root, self.root, scope), 5, 900, auto_claim=False)

    def save(self, tickets):
        self.path.write_text(json.dumps({"tickets": tickets}))

    def change(self, key, **fields):
        tickets = json.loads(self.path.read_text())["tickets"]
        self.save(tickets | {key: tickets[key] | fields})

    def started(self, slots=1):
        return [a.key for a in self.claims.starts(set(), slots, NOW) if a.kind == "start"]

    def test_only_the_tickets_in_line_are_claimed_in_their_order(self):
        line_up.add(self.root, "SIM-3")
        line_up.add(self.root, "SIM-1")
        self.assertEqual(self.started(slots=0), [])
        self.assertEqual(self.started(), ["SIM-3"])
        self.assertEqual(self.started(slots=5), ["SIM-3", "SIM-1"])
        line_up.drop(self.root, "SIM-3")
        self.assertEqual(self.started(slots=5), ["SIM-1"])

    def test_overnight_takes_the_line_first_and_then_the_rest(self):
        line_up.add(self.root, "SIM-2")
        overnight.command(self.root, "08:00", NOW)
        self.assertEqual(self.started(slots=5), ["SIM-2", "SIM-1", "SIM-3"])

    def test_a_halt_holds_the_line(self):
        line_up.add(self.root, "SIM-1")
        write_halt(self.root, Halt(all=True))
        self.assertEqual(self.started(), [])

    def test_one_that_waits_for_another_starts_once_that_is_closed(self):
        self.change("SIM-2", text="Waits for: SIM-1")
        line_up.add(self.root, "SIM-2")
        line_up.add(self.root, "SIM-3")
        self.assertEqual(self.started(), ["SIM-3"])
        self.change("SIM-1", closed=True)
        self.assertEqual(self.started(), ["SIM-2"])

    def test_a_person_can_line_up_a_ticket_they_released(self):
        said = [f"{CLAIM} alex's factory agent is taking this ticket.", f"{RELEASED} {BY_PERSON}."]
        self.change("SIM-1", comments=[{"author": "alex", "text": text, "at": NOW} for text in said])
        overnight.command(self.root, "08:00", NOW)
        self.assertEqual(self.started(slots=5), ["SIM-2", "SIM-3"])
        line_up.add(self.root, "SIM-1")
        self.assertEqual(self.started(slots=5), ["SIM-1", "SIM-2", "SIM-3"])

    def test_a_ticket_that_is_no_longer_listed_leaves_the_line(self):
        for key in ("SIM-1", "SIM-2"):
            line_up.add(self.root, key)
        line_up.keep(self.root, {"SIM-2", "SIM-3"})
        self.assertEqual(line_up.read(self.root), ["SIM-2"])

    def test_a_damaged_file_claims_nothing(self):
        for text in ("[", '{"SIM-1": 1}', "5"):
            with self.subTest(text):
                line_up_path(self.root).write_text(text)
                self.assertEqual(self.started(), [])

    def test_the_board_sends_only_a_ticket(self):
        self.assertEqual(parse("lineup SIM-1"), ["lineup", "SIM-1"])
        self.assertIsNone(parse("lineup everything"))


if __name__ == "__main__":
    unittest.main()
