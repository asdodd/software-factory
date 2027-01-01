import re
import unittest
from unittest import mock

from factory import board_page, board_tabs
from factory.board_tab import REPORTS, Tab


class TabTest(unittest.TestCase):

    def test_a_tab_has_a_place_in_the_sidebar_and_brings_its_parts(self):
        extra = Tab(
            "extra", "This & That", "<path/>", lambda source, now: "", script="made(1);", keys={"extra": {"Q": "Ask"}}
        )
        with mock.patch.object(board_tabs, "TABS", (extra,)):
            page = board_page.live_page("", 5, "nonce", "1")
        listed = ["board", "ready", "done", "recurring", "extra", "models", "issues"]
        self.assertEqual(re.findall(r'data-page="(\w+)"', page), listed)
        keys = re.findall(r'<button type="button" (?:data-page="\w+"|data-fold) data-hot="(\d)" title="([^"]+)', page)
        named = ["Dashboard", "Tickets", "This &amp; That", "Settings &amp; Help"]
        self.assertEqual(keys, [(str(at), name) for at, name in enumerate(named, 1)])
        self.assertIn('<div id="extra" class="finished tab" data-tab hidden>', page)
        self.assertIn("<h2>This &amp; That</h2>", page)
        self.assertIn('<section data-for="extra"><dl><dt>Q</dt><dd>Ask</dd></dl></section>', page)
        self.assertIn("(() => {made(1);})();", page)

    def test_a_drop_down_holds_the_tabs_of_its_group_and_is_left_out_when_empty(self):
        first, last = (
            Tab(name, name, "<path/>", lambda source, now: "", group=REPORTS, place=place)
            for name, place in (("first", 1), ("last", 2))
        )
        with mock.patch.object(board_tabs, "TABS", (last, first)):
            page = board_page.live_page("", 5, "nonce", "1")
        reports = page.partition('data-group="Factory Reports"')[2].partition("</div>")[0]
        self.assertEqual(re.findall(r'data-page="(\w+)"', reports), ["first", "last"])
        with mock.patch.object(board_tabs, "TABS", ()):
            self.assertNotIn('data-group="Factory Reports"', board_page.live_page("", 5, "nonce", "1"))

    def test_the_page_offers_no_go_to_anything_and_no_hot_key_for_it(self):
        page = board_page.live_page("", 5, "nonce", "1")
        self.assertNotIn("Go to Anything", page)
        self.assertNotIn('id="find"', page)
        self.assertNotIn("<dt>G</dt>", page)


if __name__ == "__main__":
    unittest.main()
