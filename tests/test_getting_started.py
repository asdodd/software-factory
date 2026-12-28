import json
import queue
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

from factory.board_input import reaches_outside
from factory.board_tabs import FEATURES
from factory.practice import Practice
from factory.tab_start import ALL_PAGES, IN_A_TICKET, OWN, TAB, items


class ItemsTest(unittest.TestCase):
    def test_every_feature_has_a_line_and_a_button(self):
        found = items()
        self.assertEqual(len(found), len(OWN) + len(FEATURES))
        pages = {one.go for one in found if not one.under}
        for one in found:
            with self.subTest(one.name):
                self.assertTrue(one.about)
                self.assertTrue(one.go or one.show)
                if one.under:
                    self.assertIn(one.under, pages)
                elif one.group not in (ALL_PAGES, IN_A_TICKET):
                    self.assertTrue(one.go)

    def test_what_is_switched_off_is_not_listed(self):
        names = {one.name for one in items(frozenset({"tab_todos", "extra_new_ticket"}))}
        self.assertNotIn("To-Dos", names)
        self.assertNotIn("New Ticket", names)
        self.assertIn("Line Up", names)

    def test_the_tour_takes_a_pages_words_from_the_list(self):
        with tempfile.TemporaryDirectory() as folder:
            source = type("Source", (), {"control": Path(folder)})()
            said = json.loads(TAB.views["start-tour"](source, 0))
        self.assertEqual(said["todos"], next(one.about for one in items() if one.go == "todos"))


class PracticeTest(unittest.TestCase):
    def test_no_check_that_runs_a_program_or_calls_an_address(self):
        for kind in ("command", "web"):
            line = f'environments-check {json.dumps({"checks": [{"kind": kind}]})}'
            self.assertTrue(reaches_outside(line), line)
        self.assertFalse(reaches_outside('environments-set {"checks": [{"kind": "aws-alarms"}]}'))
        self.assertFalse(reaches_outside("claim SIM-1"))

    def test_one_at_a_time_and_it_stops_by_itself(self):
        practice = Practice(minutes=0.1)
        self.addCleanup(practice.stop)
        ok, link = practice("start", 0)
        self.assertTrue(ok, link)
        self.assertEqual(practice("start", 0), (True, link))
        with urllib.request.urlopen(link.partition("#")[0]) as page:
            self.assertIn("<title>PRACTICE", page.read().decode())
        running = practice.running
        assert running
        done: queue.Queue[int] = queue.Queue()
        threading.Thread(target=lambda: done.put(running.wait()), daemon=True).start()
        self.assertEqual(done.get(timeout=60), 0)
        self.assertEqual(practice("", 0), (True, ""))


if __name__ == "__main__":
    unittest.main()
