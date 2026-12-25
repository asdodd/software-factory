import re
import unittest
from unittest import mock

from factory import board_page
from factory.board_tab import Tab


class TabTest(unittest.TestCase):
    def test_a_tab_comes_after_the_boards_own_pages_and_brings_its_parts(self):
        extra = Tab("extra", "This & That", "<path/>", lambda source, now: "", script="made(1);", keys={"Q": "Ask"})
        with mock.patch.object(board_page, "TABS", (extra,)):
            page = board_page.live_page("", 5, "nonce", "1")
        buttons = re.findall(r'data-page="(\w+)" data-hot="(\d)"', page)
        own = ["board", "ready", "done", "recurring", "models", "issues"]
        self.assertEqual(buttons, [(name, str(at)) for at, name in enumerate([*own, "extra"], 1)])
        self.assertIn('<div id="extra" class="finished tab" data-tab hidden>', page)
        self.assertIn("<h2>This &amp; That</h2>", page)
        self.assertIn("<dt>Q</dt><dd>Ask</dd>", page)
        self.assertIn("(() => {made(1);})();", page)


if __name__ == "__main__":
    unittest.main()
