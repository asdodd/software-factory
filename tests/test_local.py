"""The launcher for machines without systemd, with a real agent process that has nothing to do."""

import os
import tempfile
import time
import unittest
from io import StringIO
from pathlib import Path
from unittest import mock

from factory import local
from factory.store import read_record, update_record, write_record


class LocalTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        self.config = self.dir / "factory.toml"
        self.write()
        self.local = local.Local(self.config)
        self.addCleanup(self.local.down)

    def write(self, more=""):
        self.config.write_text(f'[supervisor]\nstate_dir = "{self.dir / "state"}"\n[agent]\nsleep_seconds = 0.1\n'
                               f'checkpoint_seconds = 1\ntickets_dir = "{self.dir / "tickets"}"\n{more}')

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
        (self.local.home / "board.pid").write_text(str(os.getppid()))
        with mock.patch("os.kill") as kill:
            self.run_it("down")
        kill.assert_not_called()

    def test_the_machine_is_kept_awake_only_while_the_supervisor_runs(self):
        with mock.patch.object(self.local, "_spawn") as spawn, mock.patch.object(self.local, "pid", return_value=42), \
                mock.patch.object(self.local, "tokens", return_value={}), mock.patch("shutil.which") as which:
            self.local.up()
            self.assertIn(["caffeinate", "-i", "-w", "42"], [call.args[1] for call in spawn.call_args_list])
            spawn.reset_mock()
            which.return_value = None
            self.local.up()
            self.assertEqual([call.args[0] for call in spawn.call_args_list], ["supervisor", "board"])

    def test_only_the_supervisor_and_the_board_get_tokens(self):
        self.write('[code]\nkind = "github"\n')
        there = {"PATH": "/bin", "HOME": "/h", "JIRA_TOKEN": "j", "CLAUDECODE": "1"}
        said = mock.Mock(returncode=0, stdout="from-gh\n")
        with mock.patch.dict(os.environ, there, clear=True), mock.patch("shutil.which", return_value="gh"), \
                mock.patch("subprocess.run", return_value=said):
            self.assertEqual(local.clean(), {"PATH": "/bin", "HOME": "/h"})
            self.assertEqual(local.Local(self.config).tokens(), {"JIRA_TOKEN": "j", "GITHUB_TOKEN": "from-gh"})
            os.environ["GITHUB_TOKEN"] = "mine"
            self.assertEqual(local.Local(self.config).tokens(), {"JIRA_TOKEN": "j", "GITHUB_TOKEN": "mine"})

    def test_what_is_not_a_ticket_is_refused(self):
        for rest in ([], ["../x"], ["A-1", "A-2"]):
            with self.subTest(rest), self.assertRaisesRegex(SystemExit, "needs one ticket"):
                local.main(["--config", str(self.config), "start", *rest])
