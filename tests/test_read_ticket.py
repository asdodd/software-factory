import tempfile
import unittest
from pathlib import Path

from factory import extra_read_ticket
from factory.board_tab import Source
from factory.store import UpNext, Waiting, write_up_next


class ReadTicketTest(unittest.TestCase):
    def page(self, key, **more):
        ticket = Waiting(
            key="A-1", title="Sort <it>", priority="High", rank=1, status="", url="https://host/1", repos=["portal"],
            created=0, waits_for=[], **more,
        )  # fmt: skip
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            write_up_next(root, UpNext(at=1, auto=False, tickets=[ticket]))
            return extra_read_ticket._ticket(Source("", root, root, root, key), 1)

    def test_the_tickets_words_are_shown_and_never_run(self):
        page = self.page("A-1", text="## Why\n<script>bad()</script>\n- one")
        for wanted in ("Sort &lt;it&gt;", '<div data-md="## Why\n&lt;script&gt;bad()&lt;/script&gt;\n- one">'):
            self.assertIn(wanted, page)
        self.assertNotIn("<script>", page)

    def test_a_list_from_before_the_text_was_kept_still_opens(self):
        self.assertIn("The ticket has no text", self.page("A-1"))

    def test_one_that_is_gone_says_so(self):
        self.assertIn("isn't up next any more", self.page("A-2"))


if __name__ == "__main__":
    unittest.main()
