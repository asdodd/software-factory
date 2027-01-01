import json
import os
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

    def tesseract(self, script):
        """The PATH with a stand-in tesseract first."""
        tools = self.temp / "tools"
        tools.mkdir(exist_ok=True)
        (tools / "tesseract").write_text(f"#!/bin/sh\n{script}\n")
        (tools / "tesseract").chmod(0o755)
        return f"{tools}{os.pathsep}{os.environ['PATH']}"

    def test_an_image_can_be_committed_unchecked_but_not_read(self):
        (self.folder / "shot.png").write_bytes(b"png")
        missing = self.tesseract("exit 1")
        command = "cd DIR && git add shot.png && git commit -m shot shot.png"
        code, _, call = self.ask(command, PATH=missing)
        self.assertEqual((code, call["command"]), (0, command.replace("DIR", str(self.folder))))
        for reads in ("cat DIR/shot.png", "cd DIR && git add shot.png && base64 shot.png"):
            with self.subTest(reads):
                _, said, call = self.ask(reads, PATH=missing)
                self.assertIn("install it", said)
        installed = self.tesseract('echo made up > "$2.txt"')
        code, said, call = self.ask("cat DIR/shot.png", PATH=installed)
        self.assertEqual((code, call["command"]), (0, f"cat {self.folder}/shot.png"), said)

    def test_a_file_that_changes_is_checked_again(self):
        self.check(False, "cat DIR/plain.md")
        (self.folder / "plain.md").write_text(f"{MARK} now\n")
        self.check_held("cat DIR/plain.md")
        (self.folder / "plain.md").write_text("made up again\n")
        self.check(False, "cat DIR/plain.md")

    def kept(self):
        """How many files are known to have passed."""
        return len(set(memoryview((self.temp / "state" / "clear.bin").read_bytes()).cast("Q")))

    def test_guards_that_run_at_once_keep_each_other_s_results(self):
        files = [self.folder / f"file{n}.md" for n in range(8)]
        for file in files:
            file.write_text("made up\n")
        with ThreadPoolExecutor(4) as pool:
            blocked = list(pool.map(self.blocked, [f"cat {file}" for file in files]))
        self.assertEqual(blocked, [False] * len(files))
        self.assertEqual(self.kept(), len(files))

    def test_a_result_is_used_again_and_takes_eight_bytes(self):
        for _ in range(2):
            self.check(False, "cat DIR/plain.md")
        self.assertEqual((self.temp / "state" / "clear.bin").stat().st_size, 8)

    def test_damaged_results_change_no_answer(self):
        state = self.temp / "state"
        state.mkdir()
        (state / "clear.bin").write_bytes(b"thirteen byte")
        (state / "documents.jsonl").write_bytes(b'\xff\n[1]\n{"a": 2}\n[3, 4]\nnull\n')
        self.check(True, "cat DIR/sub/notes.md")
        self.check(False, "cat DIR/plain.md")
        self.assertEqual(self.kept(), 1)

    def test_what_was_found_in_a_document_is_kept_until_it_changes(self):
        self.folder.joinpath("mail.eml").write_text(f"Subject: a\n\n{MARK}\n")
        kept = self.temp / "state" / "documents.jsonl"
        for _ in range(2):
            self.check_held("cat DIR/mail.eml")
        self.assertEqual(len(kept.read_text().splitlines()), 1)
        self.folder.joinpath("mail.eml").write_text("Subject: a\n\nmade up\n")
        self.check(False, "cat DIR/mail.eml")

    def check_held(self, command):
        self.assertIn("BODY", self.ask(command)[1])

    def test_the_old_database_is_removed(self):
        (self.temp / "state").mkdir()
        (self.temp / "state" / "checked.db").write_text("old")
        self.check(False, "cat DIR/plain.md")
        self.assertFalse((self.temp / "state" / "checked.db").exists())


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

    def test_a_file_the_command_names_is_left_out_and_the_others_are_read(self):
        for command in ("cd DIR && cat sub/notes.md plain.md", "grep . DIR/plain.md DIR/sub/notes.md"):
            with self.subTest(command):
                said, done = self.withheld(command)
                self.assertIn("made up", done.stdout)
                self.assertNotIn(MARK, done.stdout)
                self.assertIn(str(self.folder / "sub" / "notes.md"), said)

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

    def git(self, *args):
        who = ["-c", "user.name=a", "-c", "user.email=a@example.invalid"]
        subprocess.run(["git", "-C", str(self.folder), *who, *args], check=True, capture_output=True)

    def make_repo(self):
        """Two commits and a change after them, each to both files, and a second worktree."""
        self.git("init", "-q")
        for text in ("one", "two"):
            (self.folder / "plain.md").write_text(f"made up {text}\n")
            (self.folder / "sub" / "notes.md").write_text(f"{MARK} secret {text}\n")
            self.git("add", ".")
            self.git("commit", "-qm", text)
        self.git("worktree", "add", "-q", "../tree")
        (self.folder / "plain.md").write_text("made up three\n")
        (self.folder / "sub" / "notes.md").write_text(f"{MARK} secret three\n")

    def test_a_repo_s_history_does_not_show_it(self):
        self.make_repo()
        self.git("mv", "sub/notes.md", "sub/moved.md")
        for command in (
            "git -C DIR grep . HEAD",
            "cd DIR && git log -p | cat",
            "cd DIR && git log -L1,1:sub/notes.md",
            "cd DIR/../tree && git show HEAD:sub/*",
            "cd DIR/../tree && git show HEAD:sub/notes.md",
            "cd DIR && git diff HEAD~1 HEAD -U0",
            "cd DIR && git diff HEAD --stat; python3 -c \"import os; os.system('git show HEAD')\"",
            "cd DIR && find . -maxdepth 0 -exec git show HEAD ';'",
            "cd DIR && git diff $(echo HEAD~1)",
            "cd DIR && (cd /; true) && git show",
        ):
            with self.subTest(command):
                code, _, call = self.ask(command)
                shown = self.run_it(call["command"]).stdout if code == 0 else ""
                self.assertNotIn(MARK, shown)
                self.assertNotIn("secret", shown)

    def test_git_shows_the_other_files_changes(self):
        self.make_repo()
        for command in (
            "git -C DIR diff",
            "cd DIR && git diff HEAD~1 HEAD",
            "cd DIR && git diff HEAD -- plain.md sub/notes.md 2>&1 | head -50",
            "cd DIR && git status --short && git diff -U1 && git log --oneline -2",
            "cd DIR && git show; git show HEAD:plain.md",
            "cd DIR/sub && git diff HEAD~1",
            "cd DIR/../tree && git show --stat --patch HEAD",
            "cd DIR && grep -rn secret . ; git diff",
        ):
            with self.subTest(command):
                said, done = self.withheld(command)
                self.assertIn("made up", done.stdout, done.stderr)
                self.assertNotIn(MARK, done.stdout)
                self.assertNotIn("secret", done.stdout)
                self.assertIn("notes.md", said)

    def test_git_status_and_log_work_beside_a_search(self):
        self.make_repo()
        _, done = self.withheld("cd DIR && grep -rl nothing . ; git status --short; git log --oneline")
        self.assertIn("M plain.md", done.stdout, done.stderr)
        self.assertIn("two", done.stdout)

    def test_a_review_that_may_only_run_git_sees_the_other_changes(self):
        self.make_repo()
        allowed = {"FACTORY_ALLOWED_TOOLS": f"Read,Bash(git -C {self.folder} diff *)"}
        code, said, call = self.ask("git -C DIR diff HEAD~1 HEAD", **allowed)
        self.assertEqual(code, 0, said)
        self.assertTrue(call["command"].startswith(f"git -C {self.folder} diff HEAD~1 HEAD "))
        self.assertEqual(self.ask(call["command"], **allowed)[2]["command"], call["command"])
        shown = self.run_it(call["command"]).stdout
        self.assertIn("made up two", shown)
        self.assertNotIn("secret", shown)

    def small_limits(self, line, instead):
        """A copy of the guard in a kit of its own, with a limit that a test can reach."""
        hooks = self.temp / "kit" / "hooks"
        hooks.mkdir(parents=True)
        for path in GUARD.parent.iterdir():
            if path.is_file():
                (hooks / path.name).write_bytes(path.read_bytes())
        text = GUARD.read_text()
        self.assertEqual(text.count(line), 1)
        (hooks / GUARD.name).write_text(text.replace(line, instead))
        return hooks / GUARD.name

    def test_a_folder_that_takes_too_long_to_check_is_withheld_and_the_rest_saved(self):
        self.guard = self.small_limits("SHELL_WAIT_SECONDS = 60", "SHELL_WAIT_SECONDS = -1")
        code, said, call = self.ask("grep -r . DIR")
        self.assertIn("was not checked completely", said)
        self.assertEqual(code, 0 if MAC else 2)
        if MAC:
            self.assertNotIn("made up", self.run_it(call["command"]).stdout)
        self.guard = GUARD
        self.assertIn("made up", self.withheld("grep -r . DIR")[1].stdout)

    def test_a_folder_too_big_to_check_gives_only_the_files_the_command_names(self):
        big = self.temp / "big"
        (big / "more").mkdir(parents=True)
        for n in range(20):
            (big / "more" / f"{n}.txt").write_text("unchecked\n")
        self.guard = self.small_limits("MAX_FILES_OUTSIDE = 50000", "MAX_FILES_OUTSIDE = 15")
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
