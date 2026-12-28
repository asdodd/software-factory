"""The launcher for machines without systemd, with a real agent process that has nothing to do."""

import itertools
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from io import StringIO
from pathlib import Path
from unittest import mock

from factory import local
from factory.store import read_record, update_record, write_record
from factory.version import KIT


class LocalTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        self.config = self.dir / "factory.toml"
        self.write()
        self.local = local.Local(self.config)
        self.addCleanup(self.local.down)
        self.sandboxed = local.sandboxed
        patch = mock.patch.object(local, "sandboxed", return_value=False)
        patch.start()
        self.addCleanup(patch.stop)

    def write(self, more=""):
        self.config.write_text(
            f'[supervisor]\nstate_dir = "{self.dir / "state"}"\n[agent]\nsleep_seconds = 0.1\n'
            f'checkpoint_seconds = 1\ntickets_dir = "{self.dir / "tickets"}"\n'
            f'[launcher]\nstart = ["python3", "-m", "factory.local", "start", "{{key}}"]\n{more}'
        )

    def run_it(self, *args):
        with mock.patch("sys.stdout", new_callable=StringIO) as out:
            self.assertEqual(local.main(["--config", str(self.config), *args]), 0)
        return out.getvalue()

    def test_an_agent_runs_once_until_it_is_stopped(self):
        write_record(self.dir / "state", "A-1", {"key": "A-1"})
        self.run_it("start", "A-1")
        pid = self.local.pid("agent-A-1")
        self.assertTrue(pid)
        self.run_it("start", "A-1")
        self.assertEqual(self.local.pid("agent-A-1"), pid)
        self.assertIn("agent-A-1: running", self.run_it("status"))
        until = time.time() + 20
        update_record(self.dir / "state", "A-1", lambda r: r.update(heartbeat=0))
        while not read_record(self.dir / "state", "A-1")["heartbeat"] and time.time() < until:
            time.sleep(0.05)
        self.run_it("stop", "A-1")
        self.assertEqual((self.local.pid("agent-A-1"), self.local.agents()), (0, []))
        self.assertNotIn("Traceback", (self.local.home / "agent-A-1.log").read_text())

    def test_another_programs_process_is_never_taken_for_its_own(self):
        command = [sys.executable, "-c", "import time; time.sleep(60)", "-m", "factory.gates", "--config", "other.toml"]
        with subprocess.Popen(command, start_new_session=True) as other:
            self.addCleanup(other.kill)
            (self.local.home / "board.pid").write_text(str(other.pid))
            self.run_it("stop")
            self.assertIsNone(other.poll())
            other.kill()

    def test_the_machine_is_kept_awake_only_while_the_supervisor_runs(self):
        (self.local.home / "board.log").write_text("Open http://127.0.0.1:1/x/\n")
        with (
            mock.patch("webbrowser.open"),
            mock.patch.object(self.local, "_spawn") as spawn,
            mock.patch.object(self.local, "pid", return_value=42),
            mock.patch.object(self.local, "tokens", return_value={}),
            mock.patch("shutil.which") as which,
        ):
            self.local.up()
            self.assertIn(["caffeinate", "-i", "-w", "42"], [call.args[1] for call in spawn.call_args_list])
            spawn.reset_mock()
            which.return_value = None
            self.local.up()
            self.assertEqual([call.args[0] for call in spawn.call_args_list], ["supervisor", "board"])

    def start_all(self, running):
        """`start` with programs that only write the board's link, and what it opened in the browser."""

        def spawn(name, *_):
            if name == "board" and not running:
                with open(self.local.home / "board.log", "a") as log:
                    log.write("Open http://127.0.0.1:1/new/\nKeep it to yourself.\n")

        with (
            mock.patch.object(local.Local, "_spawn", side_effect=spawn),
            mock.patch("webbrowser.open") as browser,
            mock.patch.object(local.Local, "pid", return_value=42 if running else 0),
            mock.patch.object(local.Local, "tokens", return_value={}),
        ):
            return self.run_it(), [call.args[0] for call in browser.call_args_list]

    def test_start_prints_the_new_boards_link_and_opens_one_that_already_runs(self):
        (self.local.home / "board.log").write_text("Open http://127.0.0.1:1/old/\n")
        said, opened = self.start_all(running=False)
        self.assertIn("http://127.0.0.1:1/new/", said)
        self.assertEqual(opened, [])
        self.assertEqual(self.start_all(running=True)[1], ["http://127.0.0.1:1/new/"])

    def test_start_refuses_settings_that_start_agents_another_way_or_that_are_missing(self):
        self.config.write_text(self.config.read_text().replace("factory.local", "other"))
        with self.assertRaisesRegex(SystemExit, "another way"):
            local.main(["--config", str(self.config)])
        with self.assertRaisesRegex(SystemExit, "python3 -m factory setup"):
            local.main(["--config", str(self.dir / "none.toml"), "stop"])

    def test_in_the_guard_s_sandbox_the_factory_does_not_start(self):
        with mock.patch.object(local, "sandboxed", return_value=True), mock.patch.object(local.Local, "up") as up:
            for word in ("start", "update"):
                with self.subTest(word), self.assertRaisesRegex(SystemExit, "A person starts it, in a terminal"):
                    local.main(["--config", str(self.config), word])
            self.assertIn("supervisor: not running", self.run_it("status"))
        up.assert_not_called()

    def test_it_notices_the_sandbox(self):
        profile = '(version 1)(allow default)(deny file-write* (subpath "/private/var/empty/none"))'
        wrap = ["/usr/bin/sandbox-exec", "-p", profile]
        if sys.platform != "darwin":
            wrap = ["bwrap", "--dev-bind", "/", "/", "--unshare-pid", "--proc", "/proc"]
        ask = [sys.executable, "-B", "-c", "from factory import local; print(local.sandboxed())"]
        already = self.sandboxed()
        for command, expected in ((ask, already), ([] if already else [*wrap, *ask], True)):
            if command and (command is ask or shutil.which(command[0])):
                with self.subTest(command[0]):
                    done = subprocess.run(command, cwd=KIT, capture_output=True, text=True, timeout=30)
                    self.assertEqual(done.stdout.strip(), str(expected), done.stderr)

    def test_help_for_every_word_starts_nothing(self):
        for word in ("start", "stop", "status", "update", "passes", "supervisor", "setup", "attach", "boot"):
            for config in (self.config, self.dir / "none.toml"):
                with self.subTest(word, config=config.name):
                    command = [sys.executable, "-B", "-m", "factory", "--config", str(config), word, "--help"]
                    done = subprocess.run(command, cwd=KIT, capture_output=True, text=True, timeout=20)
                    self.assertEqual(done.returncode, 0, done.stderr)
                    self.assertIn("usage:", done.stdout)
        self.assertFalse(self.local.pid("supervisor"))

    def test_update_stops_before_it_pulls_and_starts_again_even_when_the_pull_fails(self):
        for pulled in (0, 1):
            with (
                self.subTest(pulled=pulled),
                mock.patch.object(local, "_git", side_effect=["", "main", "a1", "a1"]),
                mock.patch.object(self.local, "down") as down,
                mock.patch.object(self.local, "_merge_upstream", return_value=("", "")),
                mock.patch("subprocess.run") as run,
            ):
                steps = mock.Mock()
                steps.attach_mock(down, "down")
                steps.attach_mock(run, "run")
                run.side_effect = [mock.Mock(returncode=pulled), mock.Mock(returncode=0, stderr="")]
                if pulled:
                    with self.assertRaisesRegex(SystemExit, "could not be pulled"):
                        self.local.update()
                else:
                    self.local.update()
                self.assertEqual([call[0] for call in steps.mock_calls], ["down", "run", "run"])
                self.assertEqual([call.args[0][-1] for call in run.call_args_list], ["--ff-only", "start"])

    def test_update_leaves_a_folder_with_edits_or_another_branch_alone(self):
        for found in ([" M README.md", "main"], ["", "ai/A-1"]):
            with (
                self.subTest(found),
                mock.patch.object(local, "_git", side_effect=found),
                mock.patch.object(self.local, "down") as down,
                self.assertRaisesRegex(SystemExit, "nothing was"),
            ):
                self.local.update()
            down.assert_not_called()

    def test_time_that_passes_while_the_computer_sleeps_does_not_count_against_a_new_version(self):
        clock = itertools.count(1_000_000, 3600)
        with (
            mock.patch("time.time", side_effect=lambda: next(clock)),
            mock.patch("time.sleep"),
            mock.patch("sys.stdout", new_callable=StringIO),
            mock.patch.object(local, "read_health", side_effect=[{"at": 0}, {"at": 0}, {"at": 2}]),
            mock.patch.object(self.local, "pid", return_value=42),
            mock.patch.object(self.local, "_link", return_value="http://127.0.0.1:1/x/"),
            mock.patch("urllib.request.build_opener"),
        ):
            self.assertEqual(self.local._unhealthy(1, {"supervisor": 0, "board": 0}, ""), "")

    @mock.patch("factory.setup.env_file", return_value={"JIRA_TOKEN": "kept", "OTHER": "x"})
    def test_only_the_supervisor_and_the_board_get_tokens(self, _):
        self.write('[code]\nkind = "github"\n')
        there = {"PATH": "/bin", "HOME": "/h", "JIRA_TOKEN": "j", "CLAUDECODE": "1"}
        said = mock.Mock(returncode=0, stdout="from-gh\n")
        with (
            mock.patch.dict(os.environ, there, clear=True),
            mock.patch("shutil.which", return_value="gh"),
            mock.patch("subprocess.run", return_value=said),
        ):
            self.assertEqual(local.clean(), {"PATH": "/bin", "HOME": "/h"})
            self.assertEqual(local.Local(self.config).tokens(), {"JIRA_TOKEN": "j", "GITHUB_TOKEN": "from-gh"})
            os.environ["GITHUB_TOKEN"] = "mine"
            self.assertEqual(local.Local(self.config).tokens(), {"JIRA_TOKEN": "j", "GITHUB_TOKEN": "mine"})

    def test_what_is_not_a_ticket_is_refused(self):
        for rest in (["../x"], ["A-1", "A-2"]):
            with self.subTest(rest), self.assertRaisesRegex(SystemExit, "takes one ticket"):
                local.main(["--config", str(self.config), "start", *rest])
