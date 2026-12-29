import json
import socket
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from factory import recurring, services, suggestions, tab_fixes, tab_todos, tab_trouble, unread
from factory.board_tab import Source
from factory.probing import BAD, OK, WARN
from factory.store import events_path, unread_path

NOW = 1_000_000


class UnreadTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def look(self, **rows):
        return unread.look(self.folder, {"page": {row: parts for row, parts in rows.items()}})["page"]

    def mark(self, rows, read=True):
        unread.command(self.folder, {"page": "page", "rows": rows, "read": read})

    def test_what_is_there_first_is_read_and_what_comes_later_is_not(self):
        self.assertEqual(self.look(a={"a": "1"}), [])
        self.assertEqual(self.look(a={"a": "1"}, b={"b": "1"}), ["b"])

    def test_it_is_marked_read_and_unread_again_and_kept(self):
        self.look()
        self.look(a={"a": "1"}, b={"b": "1"})
        self.mark(["a"])
        self.assertEqual(self.look(a={"a": "1"}, b={"b": "1"}), ["b"])
        self.mark(["a"], read=False)
        self.assertEqual(self.look(a={"a": "1"}, b={"b": "1"}), ["a", "b"])
        kept = json.loads(unread_path(self.folder).read_text())
        self.assertFalse(kept["page"]["parts"]["a"]["read"])

    def test_a_change_or_a_return_makes_it_unread_again(self):
        self.look(a={"a": "1"}, b={"b": "1"})
        self.assertEqual(self.look(a={"a": "2"}), ["a"])
        self.assertEqual(self.look(a={"a": "2"}, b={"b": "1"}), ["a", "b"])

    def test_a_row_of_several_parts_is_unread_only_for_a_new_one(self):
        self.look(a={"x": "1", "y": "1"})
        self.assertEqual(self.look(a={"x": "1"}), [])
        self.assertEqual(self.look(a={"x": "1", "z": "1"}), ["a"])

    def test_a_page_that_cannot_tell_is_left_as_it_was(self):
        self.look()
        self.look(a={"a": "1"})
        self.assertEqual(unread.look(self.folder, {"page": None}), {})
        self.assertEqual(self.look(a={"a": "1"}), ["a"])

    def test_marking_needs_rows_and_a_listed_page(self):
        for asked in ({"page": "page", "rows": "a", "read": True}, {"page": "none", "rows": [], "read": True}):
            with self.assertRaises(SystemExit):
                unread.command(self.folder, asked)

    def test_only_suggestions_that_wait_are_things(self):
        for name, state in (("aa", "new"), ("bb", "dismissed")):
            item = recurring.Item(id=name, task="t", repo="r", title="T", plan="P", state=state, at=1)
            recurring.write_item(self.folder, item)
        self.assertEqual(list(unread.suggestions_waiting(self.folder)), ["aa"])

    def test_a_rough_ticket_that_fails_again_is_unread_again(self):
        source = Source("", self.folder, self.folder, self.folder)

        def rough(*failures):
            path = events_path(self.folder)
            path.parent.mkdir(parents=True, exist_ok=True)
            events = [{"at": NOW, "kind": "start", "key": "A-1"}]
            events += [{"at": NOW + at, "kind": "wake", "key": "A-1", "ok": False} for at in failures]
            path.write_text("".join(json.dumps(one) + "\n" for one in events))
            return unread.look(self.folder, {"trouble": tab_trouble.things(source, NOW + 100)})["trouble"]

        self.assertEqual(rough(1, 2), [])
        self.assertEqual(rough(1, 2), [])
        self.assertEqual(rough(1, 2, 3), ["A-1"])
        unread.command(self.folder, {"page": "trouble", "rows": ["A-1"], "read": True})
        self.assertEqual(rough(1, 2, 3), [])
        self.assertEqual(rough(1, 2, 3, 4), ["A-1"])

    def test_a_to_do_row_is_named_by_its_file_and_heading(self):
        config = self.folder / "factory.toml"
        config.write_text(f'[supervisor]\nstate_dir = "{self.folder}"\n[scope]\nrepos = ["portal"]\n')
        folder = self.folder / "repos" / "portal" / ".software-factory" / "TODO"
        folder.mkdir(parents=True)
        (folder.parent.parent / ".git").mkdir()
        (folder.parent.parent / "main.py").write_text("")
        (folder / "A-1_fix_TODO.md").write_text(
            "# To-dos: Fix\n\n- Ticket: [A-1](https://example.com/A-1)\n- Repos: [portal](https://example.com)\n"
            "- MR: branch `ai/A-1`\n- Written: 2026-12-01\n\n## Fix it\n\n**What to do:** Fix it.\n\n"
            "**Why it matters:** It breaks.\n\n**Why not in the ticket:** Later.\n\n**Where:** `main.py`\n\n"
            "**Done when:** It works.\n\n**Kind:** bug\n"
        )
        source = Source(str(config), self.folder, self.folder, self.folder / "tickets")
        self.assertEqual(list(tab_todos.things(source, NOW)), ["portal/A-1_fix_TODO.md/Fix it"])

    def fixes(self, kind, settings, *seen):
        """The unread fixes after looks at one thing, each `(status, value)`."""
        source = Source("", self.folder, self.folder, self.folder)
        looks = [(NOW + 60 * n, {"e|c|n": (status, {"load": value})}) for n, (status, value) in enumerate(seen)]
        result = {"environment": "e", "check": "c", "name": "n", "kind": kind, "status": seen[-1][0], "since": NOW}
        result.update(detail="", link="", repo="r")
        gathered = [result], looks, {"e|c|n": settings}, False
        with mock.patch.object(suggestions, "gather", return_value=gathered):
            found = tab_fixes.things(source, NOW + 60 * len(seen))
        rows = unread.look(self.folder, {"fixes": found})["fixes"]
        return len(rows)

    def read_fixes(self):
        rows = list(json.loads(unread_path(self.folder).read_text())["fixes"]["rows"])
        unread.command(self.folder, {"page": "fixes", "rows": rows, "read": True})

    def test_a_fix_that_gets_much_closer_to_its_limit_is_unread_again(self):
        def near(value):
            return self.fixes("aws-metric", {"warn_above": 100}, (WARN, value))

        unread.look(self.folder, {"fixes": {}})
        self.assertEqual(near(86), 1)
        self.read_fixes()
        self.assertEqual([near(90), near(80), near(95)], [0, 0, 0])
        self.assertEqual(near(97), 1)

    def test_a_fix_that_goes_down_more_often_is_unread_again(self):
        def down(times):
            return self.fixes("web", {}, *[(BAD, 0), (OK, 0)] * times)

        unread.look(self.folder, {"fixes": {}})
        self.assertEqual(down(3), 1)
        self.read_fixes()
        self.assertEqual(down(3), 0)
        self.assertEqual(down(4), 1)

    def test_sample_data_lists_nothing_so_the_first_real_problem_is_unread(self):
        config = self.folder / "factory.toml"
        config.write_text(f'[supervisor]\nstate_dir = "{self.folder}"\n')
        sample = tab_fixes.things(Source(str(config), self.folder, self.folder, self.folder), NOW)
        self.assertEqual(sample, {})
        unread.look(self.folder, {"fixes": sample})
        self.assertEqual(self.fixes("web", {}, (BAD, 0)), 1)

    def test_the_first_results_of_new_checks_are_unread_and_missing_ones_clear_nothing(self):
        source = Source("", self.folder, self.folder, self.folder)
        for looks, wanted in (([], {}), ([(NOW, {})], None)):
            with mock.patch.object(suggestions, "gather", return_value=([], looks, {}, False)):
                self.assertEqual(tab_fixes.things(source, NOW), wanted)
        unread.look(self.folder, {"fixes": {}})
        self.assertEqual(self.fixes("web", {}, (BAD, 0)), 1)

    def test_working_the_counts_out_asks_no_ticket_or_code_tool(self):
        config = self.folder / "factory.toml"
        config.write_text(
            f'[supervisor]\nstate_dir = "{self.folder}"\ncontrol_dir = "{self.folder}"\n'
            '[tickets]\nkind = "github"\nissues = "o/r"\n[code]\nkind = "github"\n[scope]\nrepos = ["portal"]\n'
        )
        source = Source(str(config), self.folder, self.folder, self.folder / "tickets")
        said, start = AssertionError("asked a tool"), subprocess.Popen

        def local_git_only(args, *rest, **more):
            if args[0] != "git" or {"fetch", "pull", "push", "clone", "ls-remote"} & set(args):
                raise said
            return start(args, *rest, **more)

        with (
            mock.patch.object(socket.socket, "connect", side_effect=said) as connected,
            mock.patch.object(subprocess, "Popen", side_effect=local_git_only),
            mock.patch.object(services, "make_tracker", side_effect=said) as made,
        ):
            unread.suggestions_waiting(self.folder)
            for tab in (tab_fixes.TAB, tab_todos.TAB, tab_trouble.TAB):
                tab.things(source, NOW)
        for asked in (connected, made):
            asked.assert_not_called()


if __name__ == "__main__":
    unittest.main()
