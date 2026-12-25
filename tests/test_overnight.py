import datetime
import json
import tempfile
import unittest
from pathlib import Path

from factory import overnight
from factory.board_input import parse
from factory.claims import Claims
from factory.shared import Shared
from factory.store import Halt, write_halt
from factory.tracker import READY, FileTracker, Scope

EVENING = datetime.datetime(2026, 12, 24, 23, 30).timestamp()
HOUR = 3600


class OvernightTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        ticket = {"repo": "portal", "title": "A", "text": "", "labels": [READY], "assignee": "alex", "comments": []}
        path = self.root / "tracker.json"
        path.write_text(json.dumps({"tickets": {"SIM-1": ticket, "SIM-2": ticket}}))
        scope = Scope("mine", "alex", frozenset({"SIM"}), frozenset({"portal"}))
        self.claims = Claims(Shared(FileTracker(path), self.root, self.root, scope), 5, 900, auto_claim=False)

    def started(self, now, slots=1):
        return [a.key for a in self.claims.starts(set(), slots, now) if a.kind == "start"]

    def test_it_claims_until_the_time_and_no_longer(self):
        self.assertEqual(self.started(EVENING), [])
        self.assertIn("Friday 08:00", overnight.command(self.root, "08:00", EVENING))
        self.assertEqual(self.started(EVENING), ["SIM-1"])
        self.assertEqual(self.started(EVENING + 8.4 * HOUR, slots=5), ["SIM-1", "SIM-2"])
        self.assertEqual(self.started(EVENING + 8.6 * HOUR), [])

    def test_a_time_later_today_is_today(self):
        self.assertIn("Thursday 23:45", overnight.command(self.root, "23:45", EVENING))

    def test_a_halt_and_off_both_stop_it(self):
        overnight.command(self.root, "08:00", EVENING)
        write_halt(self.root, Halt(all=True))
        self.assertEqual(self.started(EVENING), [])
        write_halt(self.root, Halt())
        self.assertEqual(self.started(EVENING), ["SIM-1"])
        overnight.command(self.root, "off", EVENING)
        self.assertEqual(self.started(EVENING), [])

    def test_a_wrong_time_or_a_damaged_file_claims_nothing(self):
        for wrong in ("8", "24:00", "08:60", ""):
            with self.subTest(wrong), self.assertRaises(SystemExit):
                overnight.command(self.root, wrong, EVENING)
        (self.root / "claim-until.json").write_text("[")
        self.assertEqual(self.started(EVENING), [])

    def test_the_board_sends_only_a_time_or_off(self):
        self.assertEqual(parse("overnight 08:00"), ["overnight", "08:00"])
        self.assertIsNone(parse("overnight shift ended"))


if __name__ == "__main__":
    unittest.main()
