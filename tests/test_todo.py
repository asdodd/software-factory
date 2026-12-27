import json
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

from factory import todo

CONFIGS = {
    "github": '[code]\nkind = "github"\nbranch_only = ["payroll"]\n[code.projects]\napp = "org/app"\n',
    "gitlab": '[code]\nkind = "gitlab"\nurl = "https://git.example.test"\n[code.projects]\napp = "group/sub/app"\n',
    "bitbucket-cloud": '[code]\nkind = "bitbucket-cloud"\n[code.projects]\napp = "team/app"\n',
    "bitbucket": '[code]\nkind = "bitbucket"\nurl = "https://bb.example.test"\n[code.projects]\napp = "PRJ/app"\n',
}
ITEM = {
    "heading": "Show how long it slept",
    "what": "Say on the board that the computer was asleep.",
    "why": "A pause looks like a stuck ticket.",
    "why_not": "It needs a Mac to try.",
    "where": "factory/board.py",
    "done_when": "- the board names the pause\n- a test covers it",
    "kind": "idea",
}


class TodoTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.clone = self.root / "app"
        self.clone.mkdir()
        subprocess.run(["git", "init", "-q", "-b", "ai/T-1", str(self.clone)], check=True)

    def add(self, host="github", clone=None, **changes):
        (self.root / "factory.toml").write_text(CONFIGS[host])
        note = {
            "key": "T-1",
            "title": "React to news",
            "ticket": "https://example.test/T-1",
            "repos": {"app": "https://example.test/app"},
            "todos": [ITEM],
            **changes,
        }
        (self.root / "note.json").write_text(json.dumps(note))
        return self.main("add", str(clone or self.clone), "--file", str(self.root / "note.json"))

    def main(self, *args):
        out = StringIO()
        config = ["--config", str(self.root / "factory.toml")] if args[0] == "add" else []
        with redirect_stdout(out):
            code = todo.main([*args, *config])
        return code, out.getvalue().strip()

    def written(self, **kwargs):
        code, said = self.add(**kwargs)
        self.assertEqual(code, 0, said)
        return Path(said)

    def test_a_written_file_passes_its_own_check(self):
        path = self.written()
        self.assertEqual(path, self.clone / ".software-factory" / "TODO" / "T-1_react-to-news_TODO.md")
        text = path.read_text()
        self.assertIn("- Ticket: [T-1: React to news](https://example.test/T-1)", text)
        self.assertIn("## Show how long it slept", text)
        self.assertIn("**Kind:** idea", text)
        self.assertEqual(self.main("check", str(path))[0], 0)

    def test_adding_again_goes_in_the_tickets_file(self):
        first = self.written()
        second = self.written(title="Another title", todos=[{**ITEM, "heading": "Second"}])
        self.assertEqual(first, second)
        self.assertEqual(second.read_text().count("\n## "), 2)
        self.assertEqual(self.main("check", str(second))[0], 0)
        with self.assertRaisesRegex(SystemExit, "already"):
            self.add()

    def test_a_subject_with_no_ticket_is_named_for_the_subject(self):
        path = self.written(key=None, ticket=None, title="Mac sleep")
        self.assertEqual(path.name, "mac-sleep_TODO.md")
        self.assertIn("- Ticket: none\n", path.read_text())
        self.assertEqual(self.main("check", str(path))[0], 0)

    def test_the_mr_line_finds_the_mr_by_its_branch(self):
        expected = {
            "github": "[ai/T-1](https://github.com/org/app/pulls?q=is%3Apr+head%3Aai%2FT-1)",
            "gitlab": (
                "[ai/T-1](https://git.example.test/group/sub/app/-/merge_requests"
                "?scope=all&state=all&source_branch=ai%2FT-1)"
            ),
            "bitbucket": "branch `ai/T-1`",
            "bitbucket-cloud": "branch `ai/T-1`",
        }
        for host, line in expected.items():
            with self.subTest(host=host):
                path = self.written(host=host, title=host, key=None, ticket=None)
                self.assertIn(f"- MR: {line}\n", path.read_text())
                self.assertEqual(self.main("check", str(path))[0], 0)

    def test_a_title_with_odd_characters_makes_a_safe_short_name(self):
        name = todo.file_name("T-1", 'Café: "../x" <CON>?*|\\ ' + "very long words " * 8)
        self.assertRegex(name, r"^T-1_cafe-x-con(-[a-z]+)+_TODO\.md$")
        self.assertLessEqual(len(name), len("T-1__TODO.md") + 40)
        self.assertEqual(todo.file_name(None, "日本"), "todo_TODO.md")
        with self.assertRaisesRegex(SystemExit, "key"):
            self.add(key="../T-1")

    def test_a_branch_only_repo_gets_no_to_do_file(self):
        payroll = self.root / "payroll"
        subprocess.run(["git", "init", "-q", "-b", "ai/T-1", str(payroll)], check=True)
        with self.assertRaisesRegex(SystemExit, "branch_only"):
            self.add(clone=payroll)
        self.assertFalse((payroll / ".software-factory").exists())
        path = self.written(repos={"payroll": "https://example.test/payroll"})
        self.assertIn("- Repos: [payroll](https://example.test/payroll)", path.read_text())

    def test_text_that_would_break_the_format_is_refused(self):
        for change in ({"kind": "chore"}, {"why": ""}, {"what": "a\n## b"}):
            with self.subTest(change=change), self.assertRaises(SystemExit):
                self.add(todos=[{**ITEM, **change}])
        self.assertEqual(list(self.clone.rglob("*.md")), [])

    def test_check_says_what_is_wrong(self):
        path = self.written()
        path.write_text(path.read_text().replace("**Where:** factory/board.py\n", ""))
        code, said = self.main("check", str(path))
        self.assertEqual(code, 1)
        self.assertIn("Show how long it slept", said)
        bad = path.with_name("Notes.md")
        bad.write_text("# Notes\n")
        self.assertIn("name", self.main("check", str(bad))[1])
