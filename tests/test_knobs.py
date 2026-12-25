"""Changing one setting in factory.toml, and leaving everything else as it was."""

import json
import os
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from factory import agent, knobs, local, supervisor
from factory.setup import Refused

FILE = """# my factory
[supervisor]
max_tickets = 3  # not more
state_dir = "state"

[scope]   # what it may take
user = "me"
projects = ["A"]
repos = [
  "portal",  # the main one
  "billing",
]

# where the code is
[code]
kind = "github"

[code.projects]
portal = "org/portal"
billing = "org/billing"
"acme.web" = "acme/web"

[agent]
first = ["claude", "[x]"]

[[environments.list]]
name = "Test"
"""


class KnobsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "factory.toml"
        self.path.write_text(FILE)
        self.path.chmod(0o600)
        patch = mock.patch.dict(os.environ)
        patch.start()
        self.addCleanup(patch.stop)
        os.environ.pop("FACTORY_RUN", None)

    def change(self, **changes):
        return knobs.command(str(self.path), json.dumps({k.replace("__", "."): v for k, v in changes.items()}))

    def lines(self):
        """(taken out, put in) since the start."""
        before, after = FILE.splitlines(), self.path.read_text().splitlines()
        return [one for one in before if one not in after], [one for one in after if one not in before]

    def test_only_the_line_of_the_setting_changes(self):
        said = self.change(supervisor__max_tickets="7")
        self.assertEqual(said, "Claimed Tickets was 3 and is now 7.")
        self.assertEqual(self.lines(), (["max_tickets = 3  # not more"], ["max_tickets = 7  # not more"]))
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.path.with_name("factory.toml.bak-board").read_text(), FILE)

    def test_a_new_setting_goes_in_its_section_and_a_new_section_at_the_end(self):
        self.change(code__branch_only="acme.web, billing", supervisor__finish_merged=False)
        self.change(agent__models__work="claude-opus-5-6", environments__every_minutes=2.5)
        cfg = tomllib.loads(self.path.read_text())
        self.assertEqual(cfg["code"]["branch_only"], ["acme.web", "billing"])
        self.assertIs(cfg["supervisor"]["finish_merged"], False)
        self.assertEqual(cfg["agent"], {"first": ["claude", "[x]"], "models": {"work": "claude-opus-5-6"}})
        self.assertEqual(cfg["environments"], {"list": [{"name": "Test"}], "every_minutes": 2.5})
        for comment in ("# my factory", "# the main one", "# where the code is", "# what it may take"):
            self.assertIn(comment, self.path.read_text())

    def test_a_list_over_several_lines_is_replaced_whole_and_none_goes_back_to_the_standard(self):
        self.change(scope__repos=["billing"])
        self.assertEqual(tomllib.loads(self.path.read_text())["scope"]["repos"], ["billing"])
        said = self.change(supervisor__max_tickets=None)
        self.assertNotIn("max_tickets", self.path.read_text())
        self.assertIn("is now 5", said)

    def test_what_makes_no_sense_changes_nothing(self):
        for changes, said in (
            ({"supervisor__max_tickets": 0}, "at least 1"),
            ({"supervisor__max_tickets": 2.5}, "whole number"),
            ({"supervisor__max_tickets": "nan"}, "whole number"),
            ({"supervisor__max_tickets": True}, "a number"),
            ({"supervisor__claim": "always"}, "one of pick, auto"),
            ({"supervisor__finish_merged": "no"}, "on or off"),
            ({"scope__repos": ""}, "can't be empty"),
            ({"scope__repos": "portal, nowhere"}, "can't name nowhere"),
            ({"agent__models__work": 'x" ]\n[launcher]'}, "one name"),
            ({"launcher__start": ["rm"]}, "isn't a setting: launcher.start"),
            ({"code__token_env": "X"}, "isn't a setting"),
            ({"supervisor__max_tickets": 4, "supervisor__max_agents": -1}, "Agents Working"),
        ):
            with self.subTest(changes), self.assertRaisesRegex(SystemExit, said):
                self.change(**changes)
        self.assertEqual(self.path.read_text(), FILE)

    def test_an_agent_can_not_change_them(self):
        os.environ["FACTORY_RUN"] = "A-1"
        with self.assertRaisesRegex(SystemExit, "only a person"):
            self.change(supervisor__max_tickets=9)
        self.assertEqual(self.path.read_text(), FILE)

    def test_a_file_written_another_way_is_written_whole_and_means_the_same(self):
        self.path.write_text('supervisor.max_tickets = 3\nscope = { user = "me", repos = ["a"] }\n')
        self.change(supervisor__max_tickets=4, scope__mode="any")
        self.assertEqual(
            tomllib.loads(self.path.read_text()),
            {"supervisor": {"max_tickets": 4}, "scope": {"user": "me", "repos": ["a"], "mode": "any"}},
        )

    def test_a_mistake_in_the_file_is_said_in_one_line(self):
        self.path.write_text("[supervisor\n")
        for words in (["settings", '{"supervisor.max_tickets": 4}'], ["status"]):
            with self.subTest(words), self.assertRaisesRegex(SystemExit, "factory.toml can't be read: .*line 1"):
                supervisor.main(["--config", str(self.path), *words])
        with self.assertRaisesRegex(SystemExit, "factory.toml can't be read: .*line 1"):
            local.main(["--config", str(self.path), "status"])

    def test_every_setting_takes_its_own_standard_value(self):
        for knob in knobs.KNOBS.values():
            usual = knobs.standard(knob)
            if usual is not None:
                with self.subTest(knob.name):
                    self.assertEqual(knobs.read(knob, usual, set()), usual)
        with self.assertRaises(Refused):
            knobs.read(knobs.KNOBS["scope.user"], "", set())

    def test_a_running_agent_takes_a_change_over(self):
        write = agent.Runner("A-1", self.path.parent, 1, {}, changed=agent.changes(str(self.path)))
        write.refresh()
        self.assertEqual(write.max_agents, 1)
        self.change(supervisor__max_agents=4, agent__quiet_minutes=3)
        os.utime(self.path, ns=(1, 1))
        write.refresh()
        self.assertEqual((write.max_agents, write.agent["quiet_minutes"]), (4, 3))
        self.path.write_text("[broken")
        with mock.patch("sys.stderr"):
            write.refresh()
        self.assertEqual(write.max_agents, 4)
