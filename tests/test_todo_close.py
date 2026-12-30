import json
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from factory import services, tab_todos, todo, todo_close
from factory.board_tab import Source
from factory.hook import FACTORY_RUN
from factory.tracker import MergeRequest

NAME = "A-1_page-the-users_TODO.md"


class Host:
    """Stands in for the code tool: it keeps the MRs it was asked to open."""

    def __init__(self):
        self.mrs: list[MergeRequest] = []
        self.texts: dict[int, str] = {}

    def open_mr(self, repo, branch, base, title, text, draft=False):
        number = len(self.mrs) + 1
        self.mrs.append(MergeRequest(repo, number, "open", "", url=f"https://code/{number}", branch=branch, base=base))
        self.texts[number] = f"{title}\n{text}"
        return self.mrs[-1]

    def find(self, repo, number):
        return self.mrs[number - 1]

    def describe(self, mr, text):
        self.texts[mr.number] = text


class CloseTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        (self.root / ".gitconfig").write_text("[user]\nname = Alex\nemail = alex@example.com\n")
        env = {"HOME": str(self.root), "XDG_CONFIG_HOME": str(self.root)}
        patched = mock.patch.dict(os.environ, env)
        patched.start()
        self.addCleanup(patched.stop)
        os.environ.pop(FACTORY_RUN, None)
        self.host = Host()
        patched_host = mock.patch.object(services, "code", return_value=self.host)
        patched_host.start()
        self.addCleanup(patched_host.stop)
        self.config = self.root / "factory.toml"
        self.write_config()
        self.origin, self.repo = self.root / "portal.git", self.root / "repos" / "portal"
        self.git("init", "-q", "--bare", "-b", "main", str(self.origin))
        self.git("clone", "-q", str(self.origin), str(self.repo))
        self.git("-C", str(self.repo), "checkout", "-q", "-B", "main")
        path = self.repo / todo.FOLDER / NAME
        path.parent.mkdir(parents=True)
        items = [
            {"heading": heading, "what": "Do it.", "why": "It helps.", "why_not": "Later.", "where": "`a.py`"}
            | {"done_when": "It works.", "kind": "bug"}
            for heading in ("Fix #12 at last", "Sort the table", "Name the page")
        ]
        path.write_text(
            "# To-dos: Page the users\n\n- Ticket: none\n- Repos: [portal](https://code/portal)\n"
            "- MR: branch `ai/A-1`\n- Written: 2026-12-24\n\n"
            + "\n".join(todo._section(one) for one in items)
        )
        self.git("-C", str(self.repo), "add", ".")
        self.git("-C", str(self.repo), "commit", "-q", "-m", "Start")
        self.git("-C", str(self.repo), "push", "-q", "origin", "main")

    def write_config(self, more='kind = "github"\n', tickets='kind = "github"\n'):
        self.config.write_text(
            f'[supervisor]\nstate_dir = "{self.root}/state"\ncontrol_dir = "{self.root}/control"\n'
            '[scope]\nuser = "alex"\nprojects = ["A"]\nrepos = ["portal"]\n'
            f'[tickets]\n{tickets}[code]\n{more}[agent]\ntickets_dir = "{self.root}/tickets"\n'
        )

    def git(self, *args):
        return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout

    def close(self, heading, how="done", **more):
        asked = {"repo": "portal", "file": NAME, "heading": heading, "how": how, **more}
        return todo_close.command(str(self.config), json.dumps(asked))

    def on(self, branch):
        return self.git("-C", str(self.origin), "show", f"{branch}:{todo.FOLDER}/{NAME}")

    def test_it_opens_an_mr_that_takes_only_that_one_out(self):
        self.assertEqual(self.close("Sort the table"), "Marked complete. Merge its MR: https://code/1")
        [mr] = self.host.mrs
        self.assertEqual(mr.base, "main")
        left = self.on(mr.branch)
        self.assertEqual(todo.problems(NAME, left), [])
        self.assertNotIn("Sort the table", left)
        self.assertIn("Name the page", left)
        self.assertIn("Sort the table", self.on("main"))
        self.assertIn("Sort the table", (self.repo / todo.FOLDER / NAME).read_text())
        self.assertEqual(list((self.root / "worktrees").iterdir()), [])

    def test_others_of_the_file_go_into_the_same_mr_and_the_last_takes_the_file(self):
        self.close("Sort the table")
        self.close("Name the page", "delete")
        self.close("Fix #12 at last")
        [mr] = self.host.mrs
        said = self.host.texts[1]
        self.assertIn("- Marked complete: Sort the table", said)
        self.assertIn("- Deleted: Name the page", said)
        files = self.git("-C", str(self.origin), "ls-tree", "-r", "--name-only", mr.branch)
        self.assertNotIn(NAME, files)

    def test_nothing_in_it_closes_a_ticket(self):
        self.close("Fix #12 at last")
        log = self.git("-C", str(self.origin), "log", "-1", "--format=%B", self.host.mrs[0].branch)
        self.assertIn("Fix 12 at last", log)
        self.assertNotIn("#12", log + self.host.texts[1])

    def test_it_is_not_asked_for_twice_while_open_and_again_once_closed(self):
        self.close("Sort the table")
        with self.assertRaisesRegex(SystemExit, "still open: https://code/1"):
            self.close("Sort the table")
        self.host.mrs[0] = MergeRequest("portal", 1, "closed", "")
        self.assertIn("https://code/2", self.close("Sort the table"))
        self.assertNotEqual(self.host.mrs[1].branch, self.host.mrs[0].branch)

    def test_what_it_refuses(self):
        for more in ({"repo": "other"}, {"file": "../../x_TODO.md"}, {"how": "merge"}):
            with self.subTest(more), self.assertRaisesRegex(SystemExit, "isn't a to-do"):
                self.close("Sort the table", **more)
        with self.assertRaisesRegex(SystemExit, "already gone from main"):
            self.close("Never written")
        with mock.patch.dict(os.environ, {FACTORY_RUN: "1"}), self.assertRaisesRegex(SystemExit, "only a person"):
            self.close("Sort the table")
        self.write_config('kind = "github"\nbranch_only = ["portal"]\n')
        with self.assertRaisesRegex(SystemExit, "branch_only"):
            self.close("Sort the table")
        self.assertEqual(self.host.mrs, [])

    def test_the_page_links_the_mr(self):
        self.close("Sort the table", "delete")
        source = Source(str(self.config), self.root / "state", self.root / "control", self.root / "tickets")
        page = tab_todos.view(source, time.time())
        self.assertEqual(page.count("Mark Complete</button>"), 3)
        self.assertEqual(page.count('href="https://code/1"'), 1)
        self.assertIn('<p class="closing">Deleted in ', page)

    def test_made_up_tickets_open_no_mr(self):
        self.write_config("", f'kind = "file"\npath = "{self.root}/tracker.json"\n')
        self.assertIn("no MR was opened", self.close("Sort the table"))
        self.assertEqual(self.host.mrs, [])


if __name__ == "__main__":
    unittest.main()
