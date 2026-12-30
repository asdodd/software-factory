import tempfile
import time
import unittest
from pathlib import Path

from factory import turns
from factory.store import read_record, update_record, write_record, write_watch


class TurnsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name)

    def ticket(self, key, rank=2, **record):
        write_record(self.state, key, {"key": key, "heartbeat": time.time(), **record})
        write_watch(self.state, key, {"rank": rank})

    def wait(self, *keys, model="sonnet"):
        """Put tickets in line behind an agent that is awake, in this order."""
        for key in keys:
            self.assertIsNone(turns.take(self.state, key, model, 0, 0))

    def test_an_open_mr_goes_first_then_the_most_urgent_then_the_longest_waiting(self):
        self.ticket("A-1")
        self.ticket("A-2")
        self.ticket("A-3", rank=0)
        self.ticket("A-4", rank=4, mrs="open")
        self.wait("A-2", "A-1", "A-3", "A-4")
        served = []
        while waiting := [key for key, _ in turns.line(self.state)]:
            for key in sorted(waiting):
                turn = turns.take(self.state, key, "sonnet", 1, 0)
                if turn:
                    with turn:
                        served.append(key)
                    break
        self.assertEqual(served, ["A-4", "A-3", "A-2", "A-1"])

    def test_several_run_at_once_up_to_the_limit(self):
        for key in ("A-1", "A-2", "A-3"):
            self.ticket(key)
        with turns.take(self.state, "A-1", "sonnet", 2, 0), turns.take(self.state, "A-2", "sonnet", 2, 0):
            self.assertIsNone(turns.take(self.state, "A-3", "sonnet", 2, 0))
        self.assertIsNotNone(turns.take(self.state, "A-3", "sonnet", 2, 0))

    def test_the_agents_awake_are_counted_and_nobody_loses_a_turn_by_it(self):
        self.assertEqual(turns.taken(self.state), 0)
        for key in ("A-1", "A-2", "A-3"):
            self.ticket(key)
        with turns.take(self.state, "A-1", "sonnet", 2, 0):
            self.assertEqual(turns.taken(self.state), 1)
            with turns.take(self.state, "A-2", "opus", 2, 0):
                self.assertEqual(turns.taken(self.state), 2)
                self.assertIsNone(turns.take(self.state, "A-3", "sonnet", 2, 0))
            self.assertEqual(turns.taken(self.state), 1)
        self.assertEqual(turns.taken(self.state), 0)

    def test_a_full_model_holds_back_only_the_tickets_that_want_it(self):
        for key in ("A-1", "A-2", "A-3"):
            self.ticket(key)
        with turns.take(self.state, "A-1", "sonnet", 3, 1):
            self.assertIsNone(turns.take(self.state, "A-2", "sonnet", 3, 1))
            with turns.take(self.state, "A-3", "opus", 3, 1) as turn:
                self.assertIsNotNone(turn)
        with turns.take(self.state, "A-2", "sonnet", 3, 1) as turn:
            self.assertIsNotNone(turn)

    def test_a_ticket_that_cant_run_any_more_does_not_hold_up_the_line(self):
        for change in ({"heartbeat": 0}, {"driver": "person"}, {"halted": True}, {"stopped": "merged"}):
            with self.subTest(change):
                self.ticket("A-1", rank=0)
                self.ticket("A-2")
                self.wait("A-1")
                update_record(self.state, "A-1", lambda r, change=change: r.update(change))
                with turns.take(self.state, "A-2", "sonnet", 1, 0) as turn:
                    self.assertIsNotNone(turn)

    def test_a_ticket_leaves_the_line_when_its_turn_comes(self):
        self.ticket("A-1")
        self.wait("A-1")
        self.assertIn("queued", read_record(self.state, "A-1"))
        with turns.take(self.state, "A-1", "sonnet", 1, 0):
            self.assertEqual(turns.line(self.state), [])
            self.assertNotIn("queued", read_record(self.state, "A-1"))


if __name__ == "__main__":
    unittest.main()
