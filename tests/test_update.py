"""`update` with real git and real processes: a copy of the kit gets a version that doesn't come up."""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from io import StringIO
from pathlib import Path
from unittest import mock

from factory import board, local, went_back
from factory.store import read_health
from factory.version import KIT, head

LOOP = "factory/loop.py"
BOARD = "factory/board.py"
PASS = "            actions = sv.reconcile()\n"
CARDS = '        if asked == "cards":\n'


class UpdateTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        self.origin, self.kit = self.dir / "origin", self.dir / "kit"
        shutil.copytree(KIT / "factory", self.origin / "factory", ignore=shutil.ignore_patterns("__pycache__"))
        (self.origin / "notes.txt").write_text("one\n")
        self.edit(BOARD, 'default="SSH_CONNECTION" not in os.environ,', "default=False,", commit=False)
        self.edit(
            "factory/local.py", "def sandboxed() -> bool:\n", "def sandboxed() -> bool:\n    return False\n", False
        )
        self.git(self.origin, "init", "-q", "-b", "main")
        self.commit()
        self.git(self.dir, "clone", "-q", str(self.origin), str(self.kit))
        (self.dir / "tracker.json").write_text(json.dumps({}))
        self.state = self.dir / "state"
        config = self.dir / "factory.toml"
        config.write_text(
            f'[supervisor]\nstate_dir = "{self.state}"\ncontrol_dir = "{self.dir / "control"}"\n'
            '[scope]\nuser = "me"\nprojects = ["A"]\nrepos = ["portal"]\n'
            f'[tickets]\nkind = "file"\npath = "{self.dir / "tracker.json"}"\n'
            f'[agent]\ntickets_dir = "{self.dir / "tickets"}"\n'
            '[launcher]\nstart = ["python3", "-B", "-m", "factory.local", "start", "{key}"]\n'
            'stop = ["python3", "-B", "-m", "factory.local", "stop", "{key}"]\n'
        )
        for patch in (
            mock.patch.dict(os.environ, {"HOME": str(self.dir)}),
            mock.patch.object(local, "KIT", self.kit),
            mock.patch.object(local, "HEALTH_SECONDS", 20),
            mock.patch("sys.stdout", new_callable=StringIO),
            mock.patch("sys.stderr", new_callable=StringIO),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.local = local.Local(config)
        self.addCleanup(self.local.down)

    def git(self, where, *args):
        who = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
        subprocess.run(["git", *who, *args], cwd=where, check=True, capture_output=True)

    def commit(self):
        self.git(self.origin, "add", "-A")
        self.git(self.origin, "commit", "-q", "-m", "version")
        return head(self.origin)

    def edit(self, name, old, new, commit=True):
        path = self.origin / name
        text = path.read_text()
        self.assertIn(old, text)
        path.write_text(text.replace(old, new, 1))
        return self.commit() if commit else ""

    def update_fails(self):
        with self.assertRaises(SystemExit) as raised:
            self.local.update()
        return str(raised.exception)

    def test_a_version_that_finishes_no_pass_is_undone_and_only_a_newer_one_is_tried(self):
        good = head(self.kit)
        self.git(self.kit, "branch", "mine")
        (self.kit / "untracked.txt").write_text("kept\n")
        bad = self.edit(LOOP, PASS, '            raise TypeError("broken pass")\n')

        said = self.update_fails()

        self.assertIn(f"in {bad[:8]} the supervisor finished no pass", said)
        self.assertIn("broken pass", said)
        self.assertIn(f"{good[:8]}, runs again", said)
        self.assertNotIn("after that either", said)
        self.assertEqual(head(self.kit), good)
        self.assertEqual((self.kit / "untracked.txt").read_text(), "kept\n")
        self.git(self.kit, "rev-parse", "--verify", "mine")
        self.assertTrue(self.local.pid("supervisor") and self.local.pid("board"))
        self.assertGreater(read_health(self.state)["at"], 0)
        setup = board.Setup(self.local.config, self.state)
        with mock.patch.object(went_back, "head", return_value=good), mock.patch("factory.check.find", return_value=[]):
            setup.look()
        self.assertIn("broken pass", setup.issues[-1]["text"])

        running = self.local.pid("supervisor")
        self.assertIn("still that one, so nothing was updated", self.update_fails())
        self.assertEqual((head(self.kit), self.local.pid("supervisor")), (good, running))

        newer = self.edit(LOOP, '            raise TypeError("broken pass")\n', PASS)
        self.local.update()
        self.assertEqual(head(self.kit), newer)
        self.assertIsNone(went_back.read(self.state))

    def test_a_board_that_cannot_show_its_tickets_is_undone(self):
        good = head(self.kit)
        self.edit(BOARD, CARDS, '        if asked == "cards":\n            raise TypeError("broken cards")\n')
        self.assertIn("the board couldn't show its tickets", self.update_fails())
        self.assertEqual(head(self.kit), good)

    def test_it_never_goes_back_twice(self):
        self.edit("notes.txt", "one", "two")
        self.local.update()
        middle = head(self.kit)
        self.edit("notes.txt", "two", "three")
        with mock.patch.object(self.local, "_unhealthy", return_value="nothing came up"):
            said = self.update_fails()
        self.assertIn("doesn't go back further", said)
        self.assertEqual(head(self.kit), middle)

    def test_an_edit_made_meanwhile_is_never_overwritten(self):
        self.edit("notes.txt", "one", "two")

        def edited(*_):
            (self.kit / "notes.txt").write_text("mine\n")
            return "nothing came up"

        with mock.patch.object(self.local, "_unhealthy", side_effect=edited):
            said = self.update_fails()
        self.assertIn("It couldn't go back", said)
        self.assertEqual((self.kit / "notes.txt").read_text(), "mine\n")
