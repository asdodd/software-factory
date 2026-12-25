"""Opening a ticket's conversation, with a stand-in for the agent's own program."""

import json
import plistlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from factory import boot
from factory.attach import attach
from factory.store import write_record
from factory.version import KIT


class AttachTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.opened, self.asked, self.said = self.dir / "opened", [], []
        write = f"import os, sys; open({str(self.opened)!r}, 'w').write(sys.argv[1] + ' ' + os.getcwd())"
        self.cfg = {
            "supervisor": {"state_dir": str(self.dir)},
            "agent": {"attach": [sys.executable, "-c", write, "{session}"]},
            "launcher": {"start": ["true"], "stop": ["true"]},
        }

    def hold(self, **record):
        write_record(self.dir, "A-1", {"key": "A-1", **record})

    def attach(self, answer=True):
        def yes(question):
            self.asked.append(question)
            return answer

        return attach("A-1", self.cfg, lambda *words: self.said.append(words) or 0, yes)

    def test_it_takes_the_ticket_opens_its_session_and_hands_it_back(self):
        self.hold(sessions={"work": "S-1", "review": "S-2"})
        self.assertEqual(self.attach(), 0)
        self.assertEqual(self.opened.read_text(), f"S-1 {KIT}")
        self.assertEqual(self.said, [("takeback", "A-1"), ("handoff", "A-1", "--confirmed")])

    def test_the_person_can_keep_it_and_is_not_asked_about_their_own(self):
        self.hold(sessions={"work": "S-1"})
        self.attach(answer=False)
        self.assertEqual(self.said, [("takeback", "A-1")])
        self.asked, self.said = [], []
        self.hold(chat="S-3", driver="person")
        self.attach()
        self.assertEqual((self.asked, self.said), ([], []))
        self.assertTrue(self.opened.read_text().startswith("S-3 "))

    def test_a_ticket_without_a_conversation_is_left_alone(self):
        for record, said in ((None, "doesn't hold A-1"), ({}, "no conversation yet")):
            if record is not None:
                self.hold(**record)
            with self.subTest(said), self.assertRaisesRegex(SystemExit, said):
                self.attach()
        self.assertEqual(self.said, [])


class BootTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        for patch in (
            mock.patch.object(Path, "home", return_value=self.home),
            mock.patch.dict("os.environ", {"PATH": "/a/bin:/b", "GITLAB_TOKEN": "s3cret"}),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def files(self):
        return {p.name: p.read_text() for p in self.home.rglob("*") if p.is_file()}

    def test_a_mac_starts_it_at_login_and_no_token_is_written(self):
        with mock.patch("sys.platform", "darwin"):
            self.assertEqual(boot.main(["status"], "/x/factory.toml", {}), "off")
            boot.main(["on"], "/x/factory.toml", {})
            self.assertEqual(boot.main(["status"], "/x/factory.toml", {}), "on")
            [text] = self.files().values()
            item = plistlib.loads(text.encode())
            self.assertEqual(
                item["ProgramArguments"][1:], ["-B", "-m", "factory", "--config", "/x/factory.toml", "start"]
            )
            self.assertEqual((item["WorkingDirectory"], item["RunAtLoad"]), (str(KIT), True))
            self.assertNotIn("s3cret", text)
            boot.main(["off"], "/x/factory.toml", {})
        self.assertEqual(self.files(), {})

    def test_with_systemd_the_units_run_this_folder_and_outlive_the_login(self):
        ran = []
        with mock.patch.object(boot, "_run", side_effect=lambda *command: ran.append(" ".join(command))):
            boot.main(["on"], "/x/factory.toml", {"launcher": {"start": ["systemctl"]}})
        files = self.files()
        self.assertEqual(sorted(files), ["factory-agent@.service", "factory-board.service", "factory-watch.service"])
        for name, text in files.items():
            with self.subTest(name):
                self.assertIn(f"\nWorkingDirectory={KIT}\n", text)
                self.assertIn('\nEnvironment="PATH=/a/bin:/b"\n', text)
                self.assertNotIn("s3cret", text)
        self.assertIn("systemctl --user enable factory-watch.service factory-board.service", ran)
        self.assertTrue(any(command.startswith("loginctl enable-linger ") for command in ran), json.dumps(ran))
