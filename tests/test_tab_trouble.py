import json
import tempfile
import unittest
from pathlib import Path

from factory import tab_trouble
from factory.board_tab import Source
from factory.store import events_path

NOW = 2_000_000


class TroubleTest(unittest.TestCase):
    def setUp(self):
        self.events = []

    def add(self, minute, kind, key, **more):
        self.events.append({"at": NOW - 86400 + minute * 60, "kind": kind, "key": key, "reason": "x", **more})

    def ticket(self, key, minutes=20):
        self.add(0, "start", key)
        self.add(minutes, "flag", key, topic="ready")

    def page(self):
        with tempfile.TemporaryDirectory() as folder:
            path = events_path(folder)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("".join(json.dumps(e) + "\n" for e in sorted(self.events, key=lambda e: e["at"])))
            return tab_trouble.view(Source("", Path(folder), Path(folder), Path(folder)), NOW)

    def test_a_ticket_that_went_well_is_not_named(self):
        self.ticket("A-1")
        self.add(5, "wake", "A-1", ok=False, error="one")
        page = self.page()
        self.assertNotIn("A-1", page)
        self.assertIn("None of them went badly", page)

    def test_each_kind_of_trouble_says_why(self):
        for key in ("A-1", "A-2", "A-3"):
            self.ticket(key)
        for minute in (3, 4):
            self.add(minute, "wake", "A-1", ok=False, error="<exit 3>")
        self.add(3, "restart", "A-2")
        for minute in (3, 4, 5):
            self.add(minute, "flag", "A-3", topic="waiting:x")
        page = self.page()
        self.assertIn("2 runs failed, the last with: &lt;exit 3&gt;", page)
        self.assertIn("restarted 1 time<", page)
        self.assertIn("asked you 3 times", page)

    def test_a_ticket_left_alone_and_a_review_that_asked_again_are_named(self):
        self.add(-3 * 1440, "start", "A-1")
        self.ticket("A-2")
        for minute in (3, 4):
            self.add(minute, "wake", "A-2", ok=True, major=True)
        page = self.page()
        self.assertIn("Nothing has happened for 4 days", page)
        self.assertIn("A review asked for changes 2 times", page)

    def test_slow_is_told_only_against_enough_others(self):
        self.ticket("SLOW-1", minutes=100)
        for n in range(3):
            self.ticket(f"A-{n}")
        self.assertNotIn("times the usual", self.page())
        self.ticket("A-9")
        self.assertIn("100 min until it was ready, 5 times the usual", self.page())

    def test_a_new_claim_starts_over(self):
        self.ticket("A-1")
        for minute in (3, 4):
            self.add(minute, "wake", "A-1", ok=False, error="one")
        self.add(60, "start", "A-1")
        self.assertNotIn("runs failed", self.page())


if __name__ == "__main__":
    unittest.main()
