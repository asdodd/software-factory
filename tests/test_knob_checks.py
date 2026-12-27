"""Whether the settings can work, asked of a ticket tool and a code tool that answer over HTTP."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from factory import knob_checks, knobs, supervisor
from factory.board_input import parse
from factory.store import Limits, Model, write_limits
from tests.test_trackers import FakeService


class ChecksTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.config = self.dir / "factory.toml"
        there = {"org/portal", "org/billing"}
        self.jira = FakeService(
            {
                ("GET", "/rest/api/2/myself"): lambda m, q, b: {"name": "me"},
                ("GET", r"/rest/api/2/project/(\w+)"): lambda m, q, b: {"key": "A"} if m[1] == "A" else None,
                ("GET", "/rest/api/2/user"): lambda m, q, b: {"name": "me"} if q["username"] == "me" else None,
            },
            "Authorization",
        )
        self.github = FakeService(
            {
                ("GET", "/user"): lambda m, q, b: {"login": "me-too"},
                ("GET", "/repos/(org/[a-z]+)"): lambda m, q, b: {"full_name": m[1]} if m[1] in there else None,
                ("GET", "/users/(.+)"): lambda m, q, b: {"login": m[1]} if m[1] in ("me-too", "ci[bot]") else None,
            },
            "Authorization",
        )
        self.addCleanup(self.github.close)
        self.addCleanup(self.jira.close)
        patch = mock.patch.dict(os.environ, {"JIRA_TOKEN": "j", "GITHUB_TOKEN": "g"})
        patch.start()
        self.addCleanup(patch.stop)
        os.environ.pop("FACTORY_RUN", None)
        self.write()

    def write(self, code="", scope=""):
        self.config.write_text(f"""
[supervisor]
state_dir = "{self.dir}"
[scope]
user = "me"
projects = ["A"]
repos = ["portal", "billing"]
{scope}
[tickets]
kind = "jira"
url = "{self.jira.url}"
repo_field = "repo"
[code]
kind = "github"
url = "{self.github.url}"
{code}
[code.projects]
portal = "org/portal"
billing = "org/billing"
gone = "org/gone"
""")

    def look(self, **given):
        asked = json.dumps({name.replace("__", "."): value for name, value in given.items()})
        return {name: (one["state"], one["why"]) for name, one in json.loads(self.run_line(asked)).items()}

    def run_line(self, asked, line="settings-check"):
        with mock.patch("builtins.print") as said:
            supervisor.main(["--config", str(self.config), *parse(f"{line} {asked}")])
        return said.call_args[0][0]

    def one(self, name, value):
        return self.look(**{name: value})[name.replace("__", ".")]

    def test_settings_that_work_are_all_good(self):
        found = self.look()
        self.assertEqual(set(found), set(knobs.KNOBS))
        self.assertEqual({name: one for name, one in found.items() if one[0] != "good"}, {})
        self.assertEqual(found["scope.repos"][1], "Found on GitHub.")

    def test_only_what_is_not_there_is_named(self):
        for name, value, said in (
            ("scope__repos", "portal, gone", "GitHub doesn't show repo org/gone"),
            ("scope__projects", ["A", "B"], "Jira doesn't show project B"),
            ("scope__user", "bob", "no user bob on Jira"),
            ("scope__user", "me-too", "no user me-too on Jira"),
            ("scope__people", "me-too, ann", "no user ann on Jira or GitHub"),
            ("scope__repos", "portal, nowhere", "can't name nowhere"),
            ("supervisor__max_agents", "0", "at least 1"),
            ("supervisor__max_agents", 2_000_000, "at most 1000000"),
        ):
            with self.subTest(value):
                state, why = self.one(name, value)
                self.assertEqual(state, "bad")
                self.assertIn(said, why)
                self.assertNotIn("portal", why.partition("the repos are")[0])
        self.assertEqual(self.one("scope__ignore", "ci[bot]")[0], "good")

    def test_a_tool_that_does_not_answer_proves_nothing_wrong(self):
        self.github.routes.clear()
        state, why = self.one("scope__repos", "portal")
        self.assertEqual(state, "unsure")
        self.assertIn("Can't check now", why)
        with mock.patch.dict(os.environ):
            del os.environ["GITHUB_TOKEN"]
            self.assertEqual(self.one("scope__people", "ann")[0], "unsure")

    def test_what_can_not_work_is_not_saved(self):
        before = self.config.read_text()
        with self.assertRaisesRegex(SystemExit, "^Repos: GitHub doesn't show repo org/gone"):
            self.run_line('{"scope.repos": "portal, gone"}', "settings")
        self.assertEqual(self.config.read_text(), before)
        self.assertIn("is now portal.", self.run_line('{"scope.repos": "portal"}', "settings"))
        self.github.routes.clear()
        self.assertIn("is now billing.", self.run_line('{"scope.repos": "billing"}', "settings"))

    def test_a_setting_that_another_one_cancels_is_pointed_out(self):
        self.write(code='branch_only = ["gone"]')
        for name, value, said in (
            ("supervisor__max_agents", 9, "more than Claimed Tickets (5)"),
            ("supervisor__max_per_model", 4, "more than Agents Working (1)"),
            ("agent__quiet_minutes", 300, "more than Hold News at Most (240 min)"),
            ("code__branch_only", "billing", ""),
        ):
            with self.subTest(name):
                state, why = self.one(name, value)
                self.assertEqual(state, "unsure" if said else "good")
                self.assertIn(said, why)
        found = self.look(scope__repos="portal", code__branch_only="billing")
        self.assertIn("doesn't work in billing", found["code.branch_only"][1])

    def test_a_model_is_looked_up_in_the_providers_list(self):
        self.assertEqual(self.one("agent__models__work", "claude-opus-5-6")[0], "unsure")
        listed = Model(model="claude-opus-5-6", name="Opus", chosen=False, shares=[], limits=[])
        write_limits(self.dir, Limits(at=1, models=[listed]))
        self.assertEqual(self.one("agent__models__work", "claude-opus-5-6")[0], "good")
        self.assertEqual(self.one("agent__models__work", "claude-opus-5-7")[0], "unsure")
        with mock.patch.dict(os.environ, {"ANTHROPIC_ADMIN_KEY": "k"}):
            state, why = self.one("agent__models__work", "claude-opus-5-7")
            self.assertEqual(self.one("agent__models__review", "gpt-luna")[0], "unsure")
        self.assertEqual((state, "It has claude-opus-5-6." in why), ("bad", True))

    def test_what_is_not_a_setting_is_refused(self):
        for asked in ('{"code.token_env": "X"}', '{"launcher.start": 1}'):
            with self.subTest(asked), self.assertRaisesRegex(SystemExit, "isn't a setting"):
                knob_checks.command(str(self.config), asked)


if __name__ == "__main__":
    unittest.main()
