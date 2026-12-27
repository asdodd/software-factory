import datetime
import json
import tempfile
import unittest
from pathlib import Path

from factory import tab_performance
from factory.board_tab import Source
from factory.store import events_path

NOW = datetime.datetime(2026, 12, 23, 12).timestamp()
HOUR, DAY = 3600, 86400


class PerformanceTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.state = Path(folder.name)
        self.events = []

    def add(self, ago, kind, key, **more):
        self.events.append({"at": NOW - ago, "kind": kind, "key": key, **more})

    def ticket(self, key, ago, took, ready, *between, reason="merged and closed"):
        self.add(ago + took, "start", key, reason="picked")
        for kind, more in between:
            self.add(ago + took - 60, kind, key, **more)
        self.add(ago + took - ready, "flag", key, topic="ready", reason="ready")
        self.add(ago, "retire", key, reason=reason)

    def page(self):
        path = events_path(self.state)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(e) + "\n" for e in sorted(self.events, key=lambda e: e["at"])))
        return tab_performance.view(Source("", self.state, self.state, self.state), NOW)

    def test_the_tiles_compare_two_weeks(self):
        self.ticket("A-1", HOUR, 3 * HOUR, HOUR)
        self.ticket("A-2", 2 * HOUR, 5 * HOUR, 2 * HOUR, ("flag", {"topic": "waiting:x", "reason": "Which?"}))
        self.ticket("A-3", 8 * DAY, 2 * HOUR, HOUR)
        page = self.page()
        self.assertIn("Tickets Merged</p><b>2</b><p>1 in", page)
        self.assertIn("Claim to Ready for You</p><b>1 h 30 min</b><p>1 h 0 min in", page)
        self.assertIn("Ready to Merged</p><b>2 h 30 min</b>", page)
        self.assertIn("Without a Question</p><b>1 of 2</b><p>1 of 1 in", page)

    def test_each_day_has_its_own_numbers(self):
        self.ticket("A-1", HOUR, 3 * HOUR, HOUR)
        self.ticket("A-2", DAY, HOUR, HOUR, ("wake", {"ok": False, "seconds": 1}))
        page = self.page()
        self.assertIn("<td>Dec 23</td><td>1</td><td>3 h 0 min</td><td>0</td><td>0</td>", page)
        self.assertIn("<td>Dec 22</td><td>1</td><td>1 h 0 min</td><td>0</td><td>1</td>", page)
        self.assertIn("<td>Week of Dec 21</td><td>2</td><td>2 h 0 min</td><td>0</td><td>1</td>", page)

    def test_a_ticket_closed_without_a_merge_is_not_counted(self):
        self.ticket("A-1", HOUR, HOUR, HOUR, reason="closed without a merge")
        self.assertIn("Tickets Merged</p><b>0</b>", self.page())

    def test_a_ticket_claimed_again_counts_from_the_last_claim(self):
        self.ticket("A-1", 9 * HOUR, HOUR, HOUR, reason="released")
        self.ticket("A-1", HOUR, 2 * HOUR, HOUR)
        self.assertIn("<td>Dec 23</td><td>1</td><td>2 h 0 min</td>", self.page())

    def test_nothing_yet(self):
        self.assertIn("Nothing has happened yet", self.page())

    def test_no_money_and_no_requests(self):
        self.ticket("A-1", HOUR, HOUR, HOUR, ("wake", {"ok": True, "seconds": 1, "requests": 77, "cost_usd": 12.5}))
        page = self.page()
        for hidden in ("77", "12.5", "$", "request"):
            self.assertNotIn(hidden, page)


if __name__ == "__main__":
    unittest.main()
