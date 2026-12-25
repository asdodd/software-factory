"""An agent with no token reaches the code tool through the supervisor, on a real socket and in real processes."""

import io
import os
import stat
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from factory import go_between, local, loop
from factory.config import load_config
from factory.version import KIT
from tests.test_tool import GitHubToolTest, ToolCase
from tests.test_trackers import T0

SECRET = "s3cret-t0ken-value"


class GoBetweenTest(ToolCase):
    kind = "github"

    def routes(self):
        echoed = [{"id": 1, "created_at": T0, "user": {"login": "bob"}, "body": f"is it {SECRET}?"}]
        return GitHubToolTest.routes(self) | {("GET", "/repos/org/portal/issues/12/comments"): lambda m, q, b: echoed}

    def setUp(self):
        super().setUp()
        with self.config.open("a") as config:
            config.write(f'[supervisor]\ncontrol_dir = "{self.dir / "control"}"\n')
        patch = mock.patch.dict(os.environ, {"TEST_TOKEN": SECRET})
        patch.start()
        self.addCleanup(patch.stop)
        self.socket = go_between.address(load_config(self.config), self.config)

    def agent(self, *args, text=None):
        """factory.tool as an agent runs it: the environment factory.local gives an agent, and a process of its own."""
        env = local.clean()
        self.assertNotIn(SECRET, "".join(env.values()))
        command = [sys.executable, "-B", "-m", "factory.tool", "--config", str(self.config), *args]
        return subprocess.run(command, cwd=KIT, env=env, input=text, capture_output=True, text=True, timeout=60)

    def supervised(self, act):
        """Run act while the supervisor's loop runs, and return what the loop logged."""

        def step(running):
            act()
            running.stop()

        with (
            mock.patch.object(loop.Loop, "step", step),
            mock.patch("time.sleep"),
            redirect_stdout(io.StringIO()) as out,
            redirect_stderr(io.StringIO()) as err,
        ):
            loop.Loop(str(self.config)).run()
        return out.getvalue() + err.getvalue()

    def test_an_agent_without_a_token_reads_its_ticket_and_never_sees_the_token(self):
        done = []
        log = self.supervised(lambda: done.append(self.agent("ticket", "portal-12")))
        self.assertEqual(done[0].returncode, 0, done[0].stderr)
        self.assertIn("portal-12: Fix it", done[0].stdout)
        self.assertIn("is it [token]?", done[0].stdout)
        self.assertEqual({token for *_, token in self.service.requests}, {f"Bearer {SECRET}"})
        self.assertNotIn(SECRET, done[0].stdout + done[0].stderr + log)
        for path in self.dir.rglob("*"):
            if path.is_file():
                self.assertNotIn(SECRET.encode(), path.read_bytes(), path)

    def test_only_its_user_can_open_the_socket_and_it_goes_when_the_supervisor_stops(self):
        modes = []
        self.supervised(lambda: modes.append(stat.S_IMODE(self.socket.stat().st_mode)))
        self.assertEqual((modes, self.socket.exists()), ([0o600], False))

    def test_without_a_supervisor_the_agent_is_told_the_token_is_missing(self):
        done = self.agent("ticket", "portal-12")
        self.assertEqual(done.returncode, 1)
        self.assertIn("token is missing", done.stderr)

    def test_what_would_merge_or_close_is_refused(self):
        done = []

        def act():
            done.append(self.agent("comment", "portal-12", "--file", "-", text="[factory] ok\n/close"))
            done.append(self.agent("describe-mr", "portal", "7", "--file", "-", text="Closes PROJ-12"))
            done.append(self.agent("merge", "portal", "7"))
            done.append(self.agent("reply", "portal", "7", "--file", "-", text="[factory] ok\n/merge"))

        self.supervised(act)
        self.assertEqual([d.returncode for d in done], [1, 1, 2, 1])
        self.assertIn("is a command to the code tool", done[0].stderr)
        self.assertIn("can close the ticket", done[1].stderr)
        self.assertEqual(self.sent, [])

    def test_the_supervisor_opens_no_file_and_takes_no_settings_an_agent_names(self):
        other = self.dir / "other.toml"
        other.write_text(self.config.read_text().replace(self.service.url, "http://127.0.0.1:1"))
        private = self.dir / "private"
        private.write_text("[factory] not for the ticket")
        argv = ["--config", str(other), "comment", "portal-12", "--file", str(private)]
        done = []
        self.supervised(lambda: done.append(go_between.ask(self.socket, argv, "[factory] hi")))
        self.assertEqual(done[0][0], 0, done[0][2])
        self.assertEqual(self.sent, [("/repos/org/portal/issues/12/comments", {"body": "[factory] hi"})])

    def test_a_key_or_thread_that_would_change_the_address_is_refused(self):
        done = []

        def act():
            done.append(self.agent("ticket", "portal-12/../../x"))
            done.append(self.agent("reply", "portal", "7", "--thread", "8/../..", "--file", "-", text="[factory] a"))

        self.supervised(act)
        self.assertIn("is not a ticket's key", done[0].stderr)
        self.assertIn("is not a thread", done[1].stderr)
        self.assertEqual(self.service.requests, [])

    def test_a_socket_path_too_long_for_a_mac_gets_a_short_one(self):
        path = go_between.address({"supervisor": {"control_dir": "d" * 200}}, self.config)
        self.assertEqual(path.parent, Path(go_between.FALLBACK).expanduser())
        self.assertLessEqual(len(os.fsencode(path)), go_between.LONGEST)


if __name__ == "__main__":
    unittest.main()
