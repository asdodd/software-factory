import tempfile
import time
import unittest
from pathlib import Path

from factory import tab_todos, todo
from factory.board_tab import Source

ITEM = {
    "heading": "Sort by <name>",
    "what": "Sort `users` by name.",
    "why": "People look for a row.",
    "why_not": "The ticket was about paging.",
    "where": "`users.py`",
    "done_when": "A click sorts.",
    "kind": "idea",
}


class ToDosTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.config = self.root / "factory.toml"
        self.config.write_text('[scope]\nuser = "alex"\nprojects = ["SIM"]\nrepos = ["portal", "gone"]\n')
        self.folder = self.root / "repos" / "portal" / todo.FOLDER
        self.folder.mkdir(parents=True)
        (self.root / "repos" / "portal" / ".git").mkdir()

    def write(self, name, *items, ticket="[SIM-4: Page the users](https://tickets.example/SIM-4)"):
        text = (
            f"# To-dos: Page the users\n\n- Ticket: {ticket}\n- Repos: [portal](https://code.example/portal)\n"
            "- MR: branch `ai/SIM-4`\n- Written: 2026-12-24\n\n"
        )
        (self.folder / name).write_text(text + "\n".join(todo._section({**ITEM, **item}) for item in items))

    def page(self):
        return tab_todos.view(Source(str(self.config), self.root, self.root, self.root / "tickets"), time.time())

    def test_bugs_come_first_and_each_names_its_ticket(self):
        self.write("SIM-4_page-the-users_TODO.md", {}, {"heading": "Paging loses a row", "kind": "bug"})
        page = self.page()
        self.assertLess(page.index("Paging loses a row"), page.index("Sort by"))
        self.assertIn('href="https://tickets.example/SIM-4"', page)
        self.assertIn("Sort by &lt;name&gt;", page)
        self.assertNotIn("<name>", page)

    def test_a_file_in_the_wrong_format_is_named_and_hides_no_other(self):
        self.write("SIM-4_page-the-users_TODO.md", {})
        self.write("other_TODO.md", {"kind": "wish"})
        page = self.page()
        self.assertIn("portal: other_TODO.md", page)
        self.assertEqual(page.count("data-row"), 1)

    def test_a_ticket_made_from_one_says_to_delete_it(self):
        self.write("paging_TODO.md", {}, ticket="none")
        page = self.page()
        self.assertIn("From no ticket", page)
        self.assertIn("paging_TODO.md` is deleted", page)

    def test_nothing_left(self):
        self.assertIn("No ticket left anything", self.page())


if __name__ == "__main__":
    unittest.main()
