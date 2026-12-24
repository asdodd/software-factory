import contextlib
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from factory import format as kit_format

STAND_IN = """
import sys
ranges = [a.split("=")[1].split("-") for a in sys.argv if a.startswith("--line-ranges=")]
for n, line in enumerate(sys.stdin.read().splitlines(), 1):
    ours = not ranges or any(int(a) <= n <= int(b) for a, b in ranges)
    print(line.replace("'", '"') if ours else line)
"""


class FormatTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.repo = Path(folder.name) / "kit"
        self.repo.mkdir()
        self.black = Path(folder.name) / "black.py"
        self.black.write_text(STAND_IN)
        self.git("init", "-q", "-b", "main")
        self.write("old.py", "a = 'a'\nb = 'b'\nc = 'c'\n")
        self.write("hooks/guard.py", "a = 'a'\n")
        self.commit()
        self.git("switch", "-q", "-c", "ai/A-1")

    def git(self, *args):
        subprocess.run(["git", "-C", str(self.repo), "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True)

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "x")

    def write(self, name, text):
        path = self.repo / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(text)

    def format(self, *args):
        said = io.StringIO()
        with (
            mock.patch.object(kit_format, "black", return_value=[sys.executable, str(self.black)]),
            contextlib.redirect_stdout(said),
        ):
            code = kit_format.main(["--repo", str(self.repo), "--base", "main", *args])
        return code, said.getvalue()

    def test_only_lines_the_branch_changed_are_formatted(self):
        self.write("old.py", "a = 'a'\nb = 'new'\nc = 'c'\n")
        self.commit()
        self.write("old.py", "a = 'a'\nb = 'new'\nc = 'c'\nd = 'd'\n")
        self.write("new.py", "a = 'a'\n")
        self.write("hooks/guard.py", "a = 'changed'\n")
        self.assertEqual(self.format()[0], 0)
        self.assertEqual((self.repo / "old.py").read_text(), "a = 'a'\nb = \"new\"\nc = 'c'\nd = \"d\"\n")
        self.assertEqual((self.repo / "new.py").read_text(), 'a = "a"\n')
        self.assertEqual((self.repo / "hooks/guard.py").read_text(), "a = 'changed'\n")

    def test_a_file_that_only_lost_lines_is_left_alone(self):
        self.write("old.py", "a = 'a'\nc = 'c'\n")
        self.assertEqual(self.format()[0], 0)
        self.assertEqual((self.repo / "old.py").read_text(), "a = 'a'\nc = 'c'\n")

    def test_a_big_change_is_written_only_when_asked_a_second_time(self):
        text = "a = 'a'\n" * kit_format.BIG
        self.write("old.py", text)
        code, said = self.format("--all")
        self.assertEqual(code, 1)
        self.assertIn(f"would change {2 * kit_format.BIG} lines in 1 files", said)
        self.assertEqual((self.repo / "old.py").read_text(), text)
        self.assertEqual(self.format("--all", "--big")[0], 0)
        self.assertEqual((self.repo / "old.py").read_text(), text.replace("'", '"'))

    def test_lines_black_cannot_break_are_named(self):
        self.write("old.py", "a = 'a'\n" + "b = 1  # " + "x" * kit_format.WIDTH + "\n")
        code, said = self.format()
        self.assertEqual(code, 1)
        self.assertIn("old.py:2", said)
        self.commit()
        self.git("branch", "-f", "main")
        self.write("old.py", (self.repo / "old.py").read_text() + "c = 1\n")
        self.assertEqual(self.format()[0], 0, "a long line main already has is not this branch's to wrap")


if __name__ == "__main__":
    unittest.main()
