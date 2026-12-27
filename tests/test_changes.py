import subprocess
import tempfile
import unittest
from pathlib import Path

from factory import extra_changes
from factory.board_tab import Source


class ChangesTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.clone = self.root / "worktrees" / "A-1" / "portal"
        self.clone.mkdir(parents=True)
        self.git("init", "-q", "-b", "main")
        self.commit({"old.py": "one\ntwo\n", "gone.py": "x\n", "moved.py": "a\nb\nc\nd\n"})
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")

    def git(self, *args):
        who = ["-c", "user.name=a", "-c", "user.email=a@example.com", "-c", "commit.gpgsign=false"]
        subprocess.run(["git", "-C", str(self.clone), *who, *args], check=True)

    def commit(self, files):
        for name, text in files.items():
            if text is None:
                (self.clone / name).unlink()
            elif isinstance(text, bytes):
                (self.clone / name).write_bytes(text)
            else:
                (self.clone / name).write_text(text)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "x")

    def page(self, key="A-1"):
        return extra_changes._changes(Source("", self.root, self.root, self.root / "tickets", key), 0)

    def test_the_branchs_own_changes_are_shown_as_text(self):
        self.commit(
            {"old.py": "one\n<b>2</b>\n", "new.py": "n\n", "gone.py": None, "moved.py": None, "to.py": "a\nb\nc\nd\n"}
        )
        page = self.page()
        self.assertIn("4 files, +2 &minus;2", page)
        self.assertIn('<span class="add">+&lt;b&gt;2&lt;/b&gt;\n</span>', page)
        self.assertIn('<span class="del">-two\n</span>', page)
        self.assertIn("<code>new.py</code> <i>new</i>", page)
        self.assertIn("<code>gone.py</code> <i>deleted</i>", page)
        self.assertIn("<code>to.py</code> <i>moved</i>", page)

    def test_a_line_that_looks_like_a_header_starts_no_file(self):
        self.commit({"old.py": "one\ntwo\ndiff --git a/x b/y\n"})
        self.assertIn("1 file, +1 &minus;0", self.page())

    def test_binary_files_and_other_encodings(self):
        self.commit({"a.bin": b"\0\1\2", "latin.txt": "caf\xe9\n".encode("latin-1")})
        page = self.page()
        self.assertIn("<code>a.bin</code> <i>binary</i>", page)
        self.assertIn("caf\ufffd", page)

    def test_a_long_diff_is_cut_and_says_so(self):
        self.commit({"long.py": "x\n" * 700})
        self.assertIn("101 more lines, in the MR", self.page())
        self.commit({f"f{n}.py": "x\n" * 599 for n in range(12)})
        self.assertIn("more files, in the MR", self.page())

    def test_the_clones_own_settings_run_nothing(self):
        ran = self.root / "ran"
        program = self.root / "program"
        program.write_text(f"#!/bin/sh\ntouch {ran}\n")
        program.chmod(0o755)
        self.commit({"old.py": "changed\n", ".gitattributes": "*.py diff=odd\n"})
        for name in ("core.fsmonitor", "diff.external", "diff.odd.textconv", "diff.odd.command", "core.pager"):
            self.git("config", name, str(program))
        ran.unlink(missing_ok=True)
        self.assertIn("+changed", self.page())
        self.assertFalse(ran.exists())

    def test_nothing_to_show(self):
        self.assertIn("Nothing is committed yet", self.page())
        self.assertIn("no clone on this computer", self.page("A-2"))
        self.assertIn("no clone on this computer", self.page(""))


if __name__ == "__main__":
    unittest.main()
