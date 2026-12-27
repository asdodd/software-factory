import os
import subprocess
import sys
import time
from pathlib import Path
from unittest import mock

from factory import lessons, recurring, recurring_run
from factory.board_tab import Source
from factory.extra_lessons import EXTRA
from factory.store import Halt, update_record, write_halt, write_record
from tests.test_recurring import RecurringCase, git

DAY = 86400
AGENT = """
import pathlib, re, subprocess, sys
prompt, mode, seen = sys.argv[3], sys.argv[1], sys.argv[2]
pathlib.Path(seen).write_text(prompt)
clone, branch = re.search(r"Work in (\\S+), which is on branch (\\S+)\\. ", prompt).groups()
out = pathlib.Path(clone).parent
if mode == "nothing":
    (out / "NOTHING.md").write_text("Already in the profile.")
elif mode == "change":
    git = ["git", "-C", clone, "-c", "user.name=a", "-c", "user.email=a@example.com"]
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "change"], check=True)
    subprocess.run([*git, "push", "-q", "origin", branch], check=True)
    (out / "TITLE.txt").write_text("Note two lessons\\n")
    (out / "MR.md").write_text("Both lessons.\\n")
print("{}")
"""
TOOL = """
import pathlib, sys
calls, fail = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
if fail.exists():
    sys.exit("the host said no")
with calls.open("a") as f:
    f.write(" ".join(sys.argv[3:]) + "\\n")
print("opened portal!1: https://example.com/mr/1")
"""


class LessonCase(RecurringCase):
    def setUp(self):
        super().setUp()
        self.remote = self.dir / "remote.git"
        git("init", "-q", "--bare", "-b", "main", self.remote)
        self.kit = self.dir / "repos" / "portal"
        git("clone", "-q", self.remote, self.kit)
        git("-C", self.kit, "commit", "-q", "--allow-empty", "-m", "first")
        git("-C", self.kit, "push", "-q", "origin", "HEAD:main")
        self.calls, self.broken, self.seen = self.dir / "calls", self.dir / "fail", self.dir / "seen"
        (self.dir / "agent.py").write_text(AGENT)
        (self.dir / "tool.py").write_text(TOOL)
        tool = [sys.executable, str(self.dir / "tool.py"), str(self.calls), str(self.broken)]
        for patched in (
            mock.patch.object(lessons, "kit_name", lambda: "portal"),
            mock.patch.object(recurring_run, "TOOL", tool),
            mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": os.devnull}),
        ):
            patched.start()
            self.addCleanup(patched.stop)

    def run_lessons(self, mode="change"):
        command = [sys.executable, str(self.dir / "agent.py"), mode, str(self.seen), "{prompt}"]
        cfg = {
            "supervisor": {
                "state_dir": str(self.state),
                "control_dir": str(self.state),
                "max_agents": 1,
                "max_per_model": 0,
                "lesson_hours": 24,
            },
            "agent": {"first": command, "model_args": []},
        }
        one = recurring_run.Recurring(lessons.TASK, cfg, self.dir)
        while one.step():
            pass

    def note(self, ticket, text, ago=2 * DAY):
        lessons.add(self.state, ticket, text, time.time() - ago)

    def branches(self):
        listed = ["git", "-C", str(self.remote), "branch", "--format=%(refname:short)"]
        return subprocess.run(listed, capture_output=True, text=True, check=True).stdout.split()

    def opened(self):
        return self.calls.read_text().splitlines() if self.calls.exists() else []


class RunTest(LessonCase):
    def test_two_tickets_lessons_go_into_one_mr(self):
        self.note("portal-1", "The profile lacks a command.")
        self.note("portal-2", "A skill step is wrong.")
        self.run_lessons()
        [call] = self.opened()
        self.assertIn("open-mr portal --branch ai/recur-lessons-", call)
        self.assertIn("--base main --title=Note two lessons", call)
        prompt = self.seen.read_text()
        self.assertIn("The profile lacks a command.", prompt)
        self.assertIn("A skill step is wrong.", prompt)
        self.assertEqual(lessons.waiting(self.state), [])
        self.assertEqual(list((self.dir / "worktrees").iterdir()), [])
        self.run_lessons()
        self.assertEqual(len(self.opened()), 1)

    def test_a_run_that_fails_before_its_mr_is_open_leaves_the_lessons(self):
        self.note("portal-1", "Kept.")
        for mode, breaks in (("crash", False), ("change", True)):
            if breaks:
                self.broken.touch()
            self.run_lessons(mode)
            self.assertEqual([one["text"] for one in lessons.waiting(self.state)], ["Kept."])
            run = recurring.read_run(self.state, lessons.TASK)
            self.assertGreater(run["retry_at"], time.time())
            self.assertEqual(self.branches(), ["main"])
            recurring.write_run(self.state, lessons.TASK, {})
        self.broken.unlink()
        self.run_lessons()
        self.assertEqual(len(self.opened()), 1)
        self.assertEqual(lessons.waiting(self.state), [])

    def test_a_branch_left_by_a_killed_run_is_deleted_by_the_next(self):
        git("-C", self.kit, "push", "-q", "origin", "HEAD:ai/recur-lessons-dead")
        recurring.write_run(self.state, lessons.TASK, {"branch": "ai/recur-lessons-dead"})
        self.note("portal-1", "Something.")
        self.run_lessons()
        self.assertNotIn("ai/recur-lessons-dead", self.branches())
        self.assertEqual(len(self.branches()), 2)

    def test_lessons_that_change_nothing_are_dropped_without_an_mr(self):
        self.note("portal-1", "Known already.")
        self.run_lessons("nothing")
        self.assertEqual((self.opened(), lessons.waiting(self.state)), ([], []))

    def test_the_run_is_told_which_unmerged_branches_change_the_kits_texts(self):
        git("-C", self.kit, "checkout", "-q", "-b", "ai/other")
        (self.kit / "AGENTS.md").write_text("A proposal.\n")
        git("-C", self.kit, "add", "AGENTS.md")
        git("-C", self.kit, "commit", "-q", "-m", "propose")
        git("-C", self.kit, "push", "-q", "origin", "ai/other")
        git("-C", self.kit, "checkout", "-q", "main")
        self.note("portal-1", "Something.")
        self.run_lessons()
        self.assertIn("- origin/ai/other\n", self.seen.read_text())


class DueTest(LessonCase):
    def test_a_day_without_a_new_lesson_starts_nothing(self):
        self.sv.lesson_hours = 24
        self.sv.tend_recurring()
        self.note("portal-1", "Taken before.")
        lessons.take(self.state, lessons.waiting(self.state), mr="https://example.com/mr/1")
        lessons.tend(self.state, 24, lambda repos: False, self.launcher, time.time() + 10 * DAY)
        self.assertEqual(self.launcher.calls, [])

    def test_a_lesson_waits_a_day_for_others_and_runs_are_a_day_apart(self):
        now = time.time()
        lessons.add(self.state, "portal-1", "One.", now)
        self.assertEqual(lessons.next_run(self.state, 24), now + DAY)
        recurring.write_run(self.state, lessons.TASK, {"last": now + 100})
        self.assertEqual(lessons.next_run(self.state, 24), now + 100 + DAY)
        self.assertIsNone(lessons.next_run(self.state, 0))

    def test_the_supervisor_starts_a_due_run_only_while_no_ticket_waits(self):
        self.sv.lesson_hours = 24
        self.note("portal-1", "Due.")
        write_record(self.state, "portal-9", {"queued": 1.0, "heartbeat": time.time()})
        self.sv.tend_recurring()
        self.assertEqual(self.launcher.calls, [])
        update_record(self.state, "portal-9", lambda r: r.pop("queued"))
        self.sv.tend_recurring()
        self.assertEqual(self.launcher.calls, [("start", "RECUR-lessons")])

    def test_a_halt_of_the_kit_starts_nothing(self):
        self.sv.lesson_hours = 24
        self.note("portal-1", "Due.")
        write_halt(self.sv.control, Halt(repos=["portal"]))
        self.sv.tend_recurring()
        self.assertEqual(self.launcher.calls, [])


class SeenTest(LessonCase):
    def test_the_command_writes_a_lesson_that_is_not_under_the_tickets_folder(self):
        config = self.dir / "factory.toml"
        config.write_text(f'[supervisor]\nstate_dir = "{self.state}"\n')
        (self.dir / "lesson.md").write_text("The command was wrong.\n")
        done = subprocess.run(
            [sys.executable, "-B", "-m", "factory.lessons", "--config", str(config), "add", "--key", "portal-1",
             "--file", str(self.dir / "lesson.md")],
            cwd=Path(__file__).parent.parent,
            capture_output=True,
            text=True,
        )  # fmt: skip
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual([one["text"] for one in lessons.waiting(self.state)], ["The command was wrong."])

    def test_a_folder_without_settings_writes_nothing_and_says_so(self):
        done = self.add_from(self.dir, "lesson")
        self.assertIn("there is no", done.stderr)
        self.assertEqual((done.returncode, list(self.dir.rglob("lessons/*.json"))), (1, []))

    def test_a_relative_state_folder_is_the_one_beside_the_settings(self):
        (self.dir / "factory.toml").write_text('[supervisor]\nstate_dir = "kept"\n')
        done = self.add_from(Path(__file__).parent.parent, "lesson", "--config", str(self.dir / "factory.toml"))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(len(lessons.waiting(self.dir / "kept")), 1)

    def add_from(self, folder, text, *config):
        return subprocess.run(
            [sys.executable, "-B", "-m", "factory.lessons", *config, "add", "--key", "portal-1", "--file", "-"],
            cwd=folder,
            env={**os.environ, "PYTHONPATH": str(Path(__file__).parent.parent)},
            input=text,
            capture_output=True,
            text=True,
        )

    def test_the_board_says_how_many_wait_and_when_the_run_is(self):
        config = self.dir / "factory.toml"
        config.write_text("")
        source = Source(str(config), self.state, self.state, self.dir / "tickets")
        shown = EXTRA.views["lessons"]
        self.assertIn("No lessons are waiting.", shown(source, time.time()))
        self.note("portal-1", "One.", ago=0)
        said = shown(source, time.time())
        self.assertIn("1 lesson is waiting.", said)
        self.assertRegex(said, r"Next run \w")
