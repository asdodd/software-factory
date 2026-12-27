import re
import tempfile
import unittest
from pathlib import Path

from factory import features
from factory.board_input import parse
from factory.board_page import live_page
from factory.board_tabs import FEATURES
from factory.store import features_off_path


class FeaturesTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.control = Path(folder.name)

    def page(self):
        return live_page("", 5, "nonce", "1", features.off(self.control))

    def test_each_one_alone_can_be_switched_off(self):
        whole = self.page()
        for one in FEATURES:
            with self.subTest(one.file):
                features.command(self.control, one.file)
                self.assertLess(len(self.page()), len(whole))
        features.command(self.control, "none")
        self.assertEqual(self.page(), whole)

    def test_all_of_them_off_leaves_the_boards_own_pages(self):
        features.command(self.control, ",".join(one.file for one in FEATURES))
        self.assertEqual(len(re.findall(r'<button type="button" data-page=', self.page())), 6)

    def test_an_unknown_name_changes_nothing(self):
        with self.assertRaises(SystemExit):
            features.command(self.control, "tab_nothing")
        self.assertFalse(features_off_path(self.control).exists())

    def test_a_damaged_file_switches_nothing_off(self):
        features_off_path(self.control).write_text("[")
        self.assertEqual(features.off(self.control), frozenset())

    def test_picks_made_before_the_files_were_renamed_still_count(self):
        features_off_path(self.control).write_text('["extra_start", "extra_pick_features"]')
        self.assertEqual(features.off(self.control), frozenset({"tab_start", "tab_pick_features"}))
        page = self.page()
        self.assertNotIn('data-page="start"', page)
        self.assertNotIn('data-page="features"', page)

    def test_the_board_sends_only_names(self):
        self.assertEqual(parse("features tab_todos,extra_since"), ["features", "tab_todos,extra_since"])
        self.assertIsNone(parse("features are missing"))


if __name__ == "__main__":
    unittest.main()
