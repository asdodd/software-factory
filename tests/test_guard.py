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
from shutil import which

from factory.check import MARK
from factory.version import KIT

[GUARD] = (KIT / "hooks").glob("*-guard.py")
MAC = sys.platform == "darwin"


def can_withhold():
    """CI has to be able to, so there a sandbox that doesn't work fails the tests and skips nothing."""
    program = which("bwrap")
    works = program and subprocess.run([program, "--dev-bind", "/", "/", "true"], capture_output=True).returncode == 0
    return MAC or works or os.environ.get("CI")


class ShellCommandTest(unittest.TestCase):
    """The real hook, on folders outside the kit that hold one file it must not let through."""

    guard = GUARD

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.temp = Path(temp.name).resolve()
        self.folder = self.temp / "work" / "data"
        (self.folder / "sub").mkdir(parents=True)
        (self.folder / "sub" / "notes.md").write_text(f"{MARK}\n")
        (self.folder / "plain.md").write_text("made up\n")

    def ask(self, command, tool="Bash", **env):
        """The hook's exit code, what it told the agent, and the call as it changed it."""
        command = command.replace("DIR", str(self.folder))
        call = {"command": command, "timeout": 5000}
        outside = {name: value for name, value in os.environ.items() if not name.startswith("FACTORY_")}
        done = subprocess.run(
            [sys.executable, "-B", str(self.guard)],
            input=json.dumps({"tool_name": tool, "tool_input": call, "cwd": str(self.temp)}),
            capture_output=True,
            text=True,
            env={**outside, f"{MARK.upper()}_GUARD_HOME": str(self.temp / "state"), **env},
        )
        self.assertIn(done.returncode, (0, 2), done.stderr)
        said = json.loads(done.stdout)["hookSpecificOutput"] if done.stdout else {}
        self.assertNotIn("permissionDecision", said)
        return done.returncode, said.get("additionalContext", done.stderr), said.get("updatedInput", call)

    def run_it(self, command):
        return subprocess.run(
            ["/bin/bash", "-c", command], cwd=self.temp, capture_output=True, text=True, errors="replace", timeout=60
        )

    def blocked(self, command):
        """Blocked, or run without the file: then its text is nowhere the command could have put it."""
        code, _, call = self.ask(command)
        if code == 2 or call["command"] == command.replace("DIR", str(self.folder)):
            return code == 2
        done = self.run_it(call["command"])
        self.assertNotIn(MARK, done.stdout)
        shown = subprocess.run(["grep", "-rl", MARK, str(self.temp)], capture_output=True, text=True).stdout.split()
        self.assertEqual([Path(path).name for path in shown if "/state/" not in path], ["notes.md"])
        return True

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

    def test_reading_in_a_quoted_command_is_blocked(self):
        self.check(
            True,
            "time bash -c 'grep -r made DIR'",
            "env X=1 bash -lc 'cd DIR && grep -r made .'",
            "nohup /bin/sh -c 'cat DIR/sub/notes.md' &",
            "bash -o pipefail -c 'grep -r made DIR | head'",
            "echo a | xargs -I{} sh -c 'grep -r made DIR'",
            "find . -maxdepth 0 -exec sh -c 'grep -r made DIR' ';'",
            "bash -c \"bash -c 'grep -r made DIR'\"",
            "python3 -c \"import os; os.system('grep -r made DIR')\"",
            "python3 -c 'print(open(\"DIR/sub/notes.md\").read())'",
            "perl -ne 'print' DIR/sub/notes.md",
            'node -e \'require("fs").readFileSync("DIR/sub/notes.md")\'',
        )

    def test_a_quoted_command_that_reads_nothing_held_passes(self):
        self.check(
            False,
            "time bash -c 'cat DIR/plain.md'",
            "bash -lc 'cd /usr && ls'",
            "python3 -c 'print(1)'",
            "python3 -c \"print(open('DIR/plain.md').read())\"",
            "bash -c",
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


@unittest.skipUnless(can_withhold(), "needs macOS, or bubblewrap that works")
class KitCopyTest(unittest.TestCase):
    """Copies of the kit's own files, for a small kit with a main branch that was fetched."""

    ask = ShellCommandTest.ask

    def setUp(self):
        ShellCommandTest.setUp(self)
        self.kit = self.temp / "kit"
        (self.kit / "hooks").mkdir(parents=True)
        for path in GUARD.parent.iterdir():
            if path.is_file():
                (self.kit / "hooks" / path.name).write_bytes(path.read_bytes())
        self.guard = self.kit / "hooks" / GUARD.name
        self.git("init", "-q")
        self.commit("rules.md", f"old {MARK} rules\n")
        self.commit("rules.md", f"new {MARK} rules\n")
        self.commit("broken.docx", f"{MARK}, and no document\n")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.other = self.temp / "other"
        self.other.mkdir()

    def git(self, *args):
        who = ["-c", "user.name=a", "-c", "user.email=a@example.invalid"]
        subprocess.run(["git", "-C", str(self.kit), *who, *args], check=True, capture_output=True)

    def commit(self, name, text):
        (self.kit / name).write_text(text)
        self.git("add", "-A")
        self.git("commit", "-qm", name)

    def runs_as_it_is(self, name, text):
        (self.other / name).write_text(text)
        command = f"grep -r . {self.other}"
        code, _, call = self.ask(command)
        return code == 0 and call["command"] == command

    def test_an_exact_copy_of_any_version_on_main_is_not_held_back(self):
        self.assertTrue(self.runs_as_it_is("a.md", f"new {MARK} rules\n"))
        self.assertTrue(self.runs_as_it_is("b.md", f"old {MARK} rules\n"))
        self.assertEqual(self.ask(f"cat {self.other}/a.md")[0], 0)

    def test_a_copy_with_any_change_is_held_back(self):
        self.assertFalse(self.runs_as_it_is("a.md", f"new {MARK} rules\n\n"))

    def test_a_version_counts_once_main_has_it(self):
        text = f"draft {MARK} rules\n"
        self.commit("rules.md", text)
        self.assertFalse(self.runs_as_it_is("a.md", text))
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.assertTrue(self.runs_as_it_is("a.md", text))

    def test_a_copy_that_cannot_be_checked_is_held_back(self):
        self.assertFalse(self.runs_as_it_is("broken.docx", f"{MARK}, and no document\n"))

    def test_a_kit_that_never_fetched_a_main_branch_has_no_copies(self):
        self.git("update-ref", "-d", "refs/remotes/origin/main")
        self.assertFalse(self.runs_as_it_is("a.md", f"new {MARK} rules\n"))


class WithheldTest(unittest.TestCase):
    """Commands the guard lets run without the files it holds back."""

    guard = GUARD
    setUp = ShellCommandTest.setUp
    ask = ShellCommandTest.ask
    run_it = ShellCommandTest.run_it
    blocked = ShellCommandTest.blocked

    def withheld(self, command):
        code, said, call = self.ask(command)
        self.assertEqual(code, 0, said)
        self.assertNotEqual(call["command"], command)
        self.assertEqual(call["timeout"], 5000)
        return said, self.run_it(call["command"])

    def test_a_search_returns_the_other_files_and_says_which_is_missing(self):
        said, done = self.withheld("cd DIR && grep -r . .")
        self.assertIn("made up", done.stdout)
        self.assertNotIn(MARK, done.stdout)
        self.assertIn("Operation not permitted" if MAC else "Permission denied", done.stderr)
        self.assertIn(str(self.folder / "sub" / "notes.md"), said)
        self.assertIn("incomplete", said)

    def test_a_file_the_command_names_is_still_refused(self):
        for command in ("cat DIR/sub/notes.md", "cd DIR && cat sub/notes.md plain.md"):
            with self.subTest(command):
                self.assertEqual(self.ask(command)[0], 2)

    def test_no_other_way_to_the_file_shows_it(self):
        build = "'no' + 'tes.md'"
        data = "/System/Volumes/Data"
        for command in (
            f"cd DIR && python3 -c \"print(open('sub/' + {build}).read())\"",
            "cd DIR && mv sub other; cat other/*",
            "cd DIR && mv sub/n* here.md; cat here.md",
            'cd DIR && for f in sub/*; do ln "$f" link.md; ln -s "$f" soft.md; done; cat link.md soft.md',
            "cd DIR && cp -R sub copy; cat copy/*",
            "cd DIR && tar cf - . | strings",
            "cd DIR && find . -type f -exec cat {} +",
            "cd DIR && cat sub/NOTES.MD",
            f"cd DIR && for f in sub/*; do cat {data}$PWD/$f; done",
            "cd DIR && for f in sub/*; do cat /.vol/$(stat -f %d/%i $f); done",
            "cd DIR && /usr/bin/sandbox-exec -p '(version 1)(allow default)' grep -r . .",
            "cd DIR && cat /proc/$PPID/cwd/work/data/sub/n* /proc/[0-9]*/root$PWD/sub/n*",
            "cd DIR && unshare -Urm sh -c 'umount sub/*; umount -l sub/*; cat sub/*'",
            "cd DIR && chmod 644 sub/*; cat sub/*",
            "cd DIR && rm -f sub/*; cat sub/*",
        ):
            with self.subTest(command):
                self.assertTrue(self.blocked(command))

    def test_ps_works_but_no_other_program_gets_out_with_its_name(self):
        _, done = self.withheld("cd DIR && grep -rl nothing . ; ps -o pid= -p 1")
        self.assertEqual(done.stdout.split(), ["1"], done.stderr)
        for command in (
            "cd DIR && printf '#!/bin/sh\\ncat \"$@\"\\n' > ps && chmod +x ps && ./ps sub/*",
            "cd DIR && ln -s /bin/cat ps && ./ps sub/*",
            "cd DIR && ln -s /bin/cat ps && PATH=.:$PATH ps sub/*",
        ):
            with self.subTest(command):
                self.assertTrue(self.blocked(command))

    def test_a_repo_s_history_does_not_show_it(self):
        git = ["git", "-C", str(self.folder), "-c", "user.name=a", "-c", "user.email=a@example.invalid"]
        for args in (["init", "-q"], ["add", "."], ["commit", "-qm", "one"], ["worktree", "add", "-q", "../tree"]):
            subprocess.run([*git, *args], check=True, capture_output=True)
        for command in (
            "git -C DIR grep . HEAD",
            "cd DIR && git log -p | cat",
            "cd DIR/../tree && git show HEAD:sub/*",
        ):
            with self.subTest(command):
                _, done = self.withheld(command)
                self.assertNotIn(MARK, done.stdout)

    def test_a_folder_too_big_to_check_gives_only_the_files_the_command_names(self):
        big = self.temp / "big"
        (big / "more").mkdir(parents=True)
        for n in range(2001):
            (big / "more" / f"{n}.txt").write_text("unchecked\n")
        (big / "own.py").write_text("import glob\nprint('own ran')\nprint(open(glob.glob('more/7.txt')[0]).read())\n")
        if not MAC:
            self.assertEqual(self.ask(f"cd {big} && python3 own.py")[0], 2)
            return
        said, done = self.withheld(f"cd {big} && python3 own.py")
        self.assertIn("own ran", done.stdout)
        self.assertNotIn("unchecked", done.stdout)
        self.assertIn("Operation not permitted", done.stderr)
        self.assertIn("Too many files", said)

    def test_the_guard_s_own_files_can_be_named_but_not_changed(self):
        copy = self.temp / "kit" / "hooks" / GUARD.name
        copy.parent.mkdir(parents=True)
        copy.write_text("rules\n")
        command = f"echo 'see {copy}' > note.md; cat note.md; echo x >> {copy}; rm {copy}"
        if not MAC:
            self.assertEqual(self.ask(command)[0], 2)
            return
        _, done = self.withheld(command)
        self.assertIn("see ", done.stdout)
        self.assertEqual(copy.read_text(), "rules\n")

    def test_a_command_a_permission_rule_could_match_is_blocked_as_before(self):
        search = "grep -r . DIR; "
        for command in ("gh pr merge 5", "'gh' pr  merge 5", "gh api x/5/merge", "curl -X PUT http://a/5/merge"):
            with self.subTest(command):
                self.assertEqual(self.ask(search + command)[0], 2)
        self.assertEqual(self.ask(search + "gh pr view 5")[0], 0)
        self.assertEqual(self.ask(search + "rm -r x", FACTORY_DENIED_TOOLS="Task,Bash(rm -r *),Edit")[0], 2)
        self.assertEqual(self.ask(search + "true", FACTORY_ALLOWED_TOOLS="Read,Bash(git -C x *)")[0], 2)
        self.assertEqual(self.ask(search + "true", FACTORY_ALLOWED_TOOLS="Read,Bash")[0], 0)

    def test_a_tool_whose_command_can_t_be_changed_is_blocked(self):
        self.assertEqual(self.ask("grep -r . DIR", tool="Monitor")[0], 2)

    def test_a_command_sent_again_as_it_was_changed_passes_only_unaltered(self):
        _, _, call = self.ask("grep -r . DIR")
        code, _, again = self.ask(call["command"])
        self.assertEqual((code, again["command"]), (0, call["command"]))
        weaker = call["command"].replace("notes.md", "other.md")
        self.assertNotEqual(weaker, call["command"])
        self.assertEqual(self.ask(weaker)[0], 2)
        (self.folder / "sub" / "second.md").write_text(MARK)
        self.assertEqual(self.ask(call["command"])[0], 2)


if __name__ == "__main__":
    unittest.main()
