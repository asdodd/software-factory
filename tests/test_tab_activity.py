import tempfile
import time
import unittest
from pathlib import Path

from factory import tab_activity
from factory.board_tab import Source
from factory.store import events_path, log_event


class ActivityTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.state = Path(folder.name)

    def page(self):
        return tab_activity.view(Source("", self.state, self.state, self.state), time.time())

    def test_what_happened_is_said_in_words_newest_first(self):
        log_event(self.state, "start", "A-1", reason="a person picked it")
        log_event(self.state, "wake", "A-1", role="work", ok=True, seconds=3900)
        log_event(self.state, "wake", "A-1", role="review", ok=False, seconds=20, error="exit code 3")
        log_event(self.state, "clear", "A-1", reason="nothing to tell")
        page = self.page()
        said = [
            "reviewer&#x27;s run failed after under a minute: exit code 3",
            "worked for 1 h 5 min",
            "a person picked it",
        ]
        places = [page.index(text) for text in said]
        self.assertEqual(places, sorted(places))
        self.assertNotIn("nothing to tell", page)

    def test_a_correction_and_a_kit_change_are_said_in_words(self):
        log_event(self.state, "correction", "A-1")
        log_event(self.state, "kit_change", "-", changes=["abc123 Shorter review"])
        page = self.page()
        self.assertIn("A person commented on it", page)
        self.assertIn("The factory now runs with: abc123 Shorter review", page)
        self.assertNotIn('data-kind="Agent Runs"', page)

    def test_text_from_outside_is_escaped(self):
        log_event(self.state, "flag", "A-1", reason="<img src=x>")
        self.assertIn("&lt;img src=x&gt;", self.page())

    def test_a_damaged_line_and_a_kind_from_a_newer_factory_do_not_hide_the_rest(self):
        log_event(self.state, "newkind", "A-1", reason="went well")
        with open(events_path(self.state), "a") as f:
            f.write("{half a li\n")
        log_event(self.state, "cleaned", "A-1")
        page = self.page()
        self.assertIn("Newkind went well", page)
        self.assertIn("Marked as cleaned up", page)

    def test_only_the_newest_are_read_from_a_long_log(self):
        for i in range(tab_activity.SHOWN + 5):
            log_event(self.state, "cleaned", f"A-{i}")
        self.assertEqual(self.page().count("data-row"), tab_activity.SHOWN)

    def test_what_is_said_again_and_again_is_one_row(self):
        for key in ("A-1", "A-1", "A-1", "A-2"):
            log_event(self.state, "interrupt", key, reason="halted")
        page = self.page()
        self.assertEqual(page.count("data-row"), 2)
        self.assertIn("halted (3 times)", page)

    def test_an_empty_log_says_so(self):
        self.assertIn("Nothing has happened yet", self.page())


if __name__ == "__main__":
    unittest.main()
