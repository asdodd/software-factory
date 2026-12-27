import contextlib
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from factory.check import MARK
from factory.version import KIT

[GUARD] = (KIT / "hooks").glob("*-guard.py")


class ShellCommandTest(unittest.TestCase):
    """The real hook, on folders outside the kit that hold one file it must not let through."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.temp = Path(temp.name).resolve()
        self.folder = self.temp / "work" / "data"
        (self.folder / "sub").mkdir(parents=True)
        (self.folder / "sub" / "notes.md").write_text(f"{MARK}\n")
        (self.folder / "plain.md").write_text("made up\n")

    def blocked(self, command):
        command = command.replace("DIR", str(self.folder))
        done = subprocess.run(
            [sys.executable, "-B", str(GUARD)],
            input=json.dumps({"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(self.temp)}),
            capture_output=True,
            text=True,
            env={**os.environ, f"{MARK.upper()}_GUARD_HOME": str(self.temp / "state")},
        )
        self.assertIn(done.returncode, (0, 2), done.stderr)
        return done.returncode == 2

    def check(self, blocked, *commands):
        for command in commands:
            with self.subTest(command):
                self.assertEqual(self.blocked(command), blocked)

    def test_going_to_a_folder_passes(self):
        self.check(
            False,
            "cd DIR",
            "cd DIR && ls",
            "cd DIR; git status | head -5",
            "(cd DIR && git status) | head -5",
            "true;cd DIR && git log --oneline | grep python",
            "cd DIR && cat plain.md",
            "cd DIR && grep -n made plain.md | wc -l",
            "git -C DIR status | tail -2",
        )

    def test_a_path_in_a_quoted_text_that_nothing_reads_passes(self):
        self.check(
            False,
            'echo "DIR" && python3 -V',
            'printf "%s" "see (DIR/sub/notes.md)"',
            'git commit -m "DIR/sub/notes.md" 2>&1 | tail -3',
            'gh issue comment 1 --body "moved, DIR/sub/notes.md" | head -1',
        )

    def test_reading_a_file_there_is_blocked(self):
        self.check(
            True,
            "cat DIR/sub/notes.md",
            'bash -c "cat DIR/sub/notes.md"',
            "grep -r made DIR",
            "cp -r DIR elsewhere",
            "rsync -a DIR/ elsewhere",
        )

    def test_reading_after_a_cd_is_blocked(self):
        self.check(
            True,
            "cd DIR && grep -r made .",
            "cd DIR && grep -r made",
            "cd DIR && rg made",
            "cd DIR; cat sub/notes.md",
            "cd DIR\ncat sub/notes.md",
            "cd DIR # there\ngrep -r made .",
            "(cd DIR && find . -type f)",
            "cd DIR && git grep made",
            "git -C DIR show HEAD:sub/notes.md",
            "cd DIR && cp -R . elsewhere",
            "cd DIR && sed '1r sub/notes.md' plain.md",
            "cd DIR && sed 'R sub/notes.md' plain.md",
        )

    def test_reading_through_a_pipe_is_blocked(self):
        self.check(
            True,
            "cd DIR && ls | xargs cat",
            "cd DIR && echo | grep --directories=recurse made",
            "cd DIR && printf 'notes.md\\0' | wc --files0-from=-",
            "cd DIR && printf 'notes.md\\0' | sort --files0-from=-",
            "printf 'DIR/sub/notes.md\\0' | sort --files0-from=-",
            'echo "DIR" | xargs grep -r made',
            '(echo "DIR") | xargs grep -r made',
            'echo "DIR/sub/notes.md" | xargs cat',
            'echo "DIR/sub/notes.md" > list; cat $(cat list)',
        )

    def test_reading_through_a_variable_is_blocked(self):
        self.check(
            True,
            "D=DIR; grep -r made $D",
            "cd DIR; F=sub/notes.md; cat $F",
            'echo "DIR/sub/notes.md"; cat $_',
            "printf -v D DIR; grep -r made $D",
        )

    def test_reading_through_a_glob_is_blocked(self):
        self.check(True, "cat DIR/*/*.md", "cd DIR && cat */notes.md", "cd DIR && head -1 s*/*")

    def test_reading_through_a_substitution_is_blocked(self):
        self.check(
            True,
            "cd DIR && cat $(ls sub)",
            'cd DIR && echo "$(cat sub/*)"',
            "grep -r made `echo DIR`",
            'echo "$(cat DIR/sub/notes.md)"',
        )

    def test_a_file_that_changes_is_checked_again(self):
        self.check(False, "cat DIR/plain.md")
        (self.folder / "plain.md").write_text(f"{MARK} now\n")
        self.check(True, "cat DIR/plain.md")
        (self.folder / "plain.md").write_text("made up again\n")
        self.check(False, "cat DIR/plain.md")

    def kept(self):
        with contextlib.closing(sqlite3.connect(self.temp / "state" / "checked.db")) as db:
            return {os.fsdecode(path) for (path,) in db.execute("SELECT path FROM checked")}

    def test_guards_that_run_at_once_keep_each_other_s_results(self):
        files = [self.folder / f"file{n}.md" for n in range(8)]
        for file in files:
            file.write_text("made up\n")
        with ThreadPoolExecutor(4) as pool:
            blocked = list(pool.map(self.blocked, [f"cat {file}" for file in files]))
        self.assertEqual(blocked, [False] * len(files))
        self.assertLessEqual({str(file) for file in files}, self.kept())

    def test_a_damaged_list_of_results_is_made_again(self):
        (self.temp / "state").mkdir()
        (self.temp / "state" / "checked.db").write_text("not a database, but long enough to look at\n" * 40)
        self.check(True, "cat DIR/sub/notes.md")
        self.check(False, "cat DIR/plain.md")
        self.assertEqual(self.kept(), {str(self.folder / "plain.md")})

    def test_a_list_of_results_in_use_elsewhere_changes_no_answer(self):
        self.check(False, "cat DIR/plain.md")
        with contextlib.closing(sqlite3.connect(self.temp / "state" / "checked.db")) as db:
            db.execute("BEGIN EXCLUSIVE")
            self.check(True, "cat DIR/sub/notes.md")
            self.check(False, "cat DIR/plain.md")


if __name__ == "__main__":
    unittest.main()
