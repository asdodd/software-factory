"""Whether the settings can work, asked of a ticket tool and a code tool that answer over HTTP."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from factory import git_access, knob_checks, knobs, supervisor
from factory.board_input import parse
from factory.config import load_config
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
                ("GET", r"/rest/api/2/project/(\w+)"): lambda m, q, b: (
                    {"key": "A", "issueTypes": [{"id": "3", "name": "Task", "subtask": False}]} if m[1] == "A" else None
                ),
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
        no_git = mock.patch.object(git_access, "problems", return_value=[])
        no_git.start()
        self.addCleanup(no_git.stop)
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
        self.write("[agent.models]\nwork = 'claude-opus-5-6'\nreview = 'claude-sonnet-5-6'")
        listed = [
            Model(model=name, name=name, chosen=False, shares=[], limits=[])
            for name in ("claude-opus-5-6", "claude-sonnet-5-6")
        ]
        write_limits(self.dir, Limits(at=1, models=listed))
        found = self.look()
        cfg = load_config(self.config)
        shown = {name for name, one in knobs.KNOBS.items() if one.when is None or one.when(cfg)}
        self.assertEqual(set(found), shown)
        self.assertLess(shown, set(knobs.KNOBS))
        self.assertEqual({name: one for name, one in found.items() if one[0] != "good"}, {})
        self.assertEqual(found["scope.repos"][1], "Found on GitHub.")

    def test_only_what_is_not_there_is_named(self):
        for name, value, said in (
            ("scope__repos", "portal, gone", "GitHub doesn't show repo org/gone"),
            ("scope__projects", ["A", "B"], "Jira doesn't show project B"),
            ("scope__user", "bob", "no user bob on Jira"),
            ("scope__user", "me-too", "no user me-too on Jira"),
            ("scope__people", "me-too, ann", "no user ann on Jira or GitHub"),
            ("scope__reviewers", "me-too, ann", "no user ann on GitHub"),
            ("scope__reviewers", "me", "no user me on GitHub"),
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

    def test_a_jira_project_that_asks_for_more_than_the_factory_fills_is_noted(self):
        fields = [
            {"fieldId": "summary", "name": "Summary", "required": True, "hasDefaultValue": False},
            {"fieldId": "reporter", "name": "Reporter", "required": True, "hasDefaultValue": False},
            {"fieldId": "priority", "name": "Priority", "required": True, "hasDefaultValue": True},
            {"fieldId": "customfield_1", "name": "Team", "required": True, "hasDefaultValue": False},
            {"fieldId": "customfield_2", "name": "Notes", "required": False, "hasDefaultValue": False},
        ]
        path = ("GET", r"/rest/api/2/issue/createmeta/A/issuetypes/3")
        for listed, state in ((fields, "unsure"), (fields[:3], "good")):
            self.jira.routes[path] = lambda m, q, b, all=listed: {
                "values": all[int(q["startAt"]) :][:2],
                "total": len(all),
            }
            found, why = self.one("scope__projects", ["A"])
            self.assertEqual(found, state)
            self.assertEqual("asks for Team. Make that optional for the type Task" in why, state == "unsure")
            self.assertNotIn("Can't check", why)

    def test_a_project_that_is_a_missing_repo_of_issues_is_wrong(self):
        text = self.config.read_text()
        start, end = text.index("[tickets]"), text.index("[code]")
        for path, state in (("org/portal", "good"), ("org/gone", "bad")):
            with self.subTest(path):
                tickets = f'[tickets]\nkind = "github"\nurl = "{self.github.url}"\nissues = "{path}"\nproject = "A"\n'
                self.config.write_text(text[:start] + tickets + text[end:])
                self.assertEqual(self.one("scope__projects", "A")[0], state)

    def test_a_missing_repo_on_bitbucket_cloud_is_wrong(self):
        there = {
            ("GET", r"/repositories/org/portal|/workspaces/org/permissions/repositories/portal"): lambda m, q, b: {
                "values": []
            }
        }
        cloud = FakeService(there, "Authorization")
        self.addCleanup(cloud.close)
        text = self.config.read_text().replace('kind = "github"', 'kind = "bitbucket-cloud"')
        self.config.write_text(text.replace(self.github.url, cloud.url))
        with mock.patch.dict(os.environ, {"BITBUCKET_TOKEN": "b"}):
            state, why = self.one("scope__repos", "gone")
            self.assertEqual((state, "doesn't show repo org/gone" in why), ("bad", True), why)
            state, why = self.one("scope__repos", "portal")
            self.assertEqual(state, "good", why)

    def test_a_value_in_the_file_that_makes_no_sense_is_marked_and_the_rest_still_checked(self):
        self.config.write_text(self.config.read_text().replace("[supervisor]", '[supervisor]\nmax_agents = "many"'))
        found = self.look()
        self.assertEqual((found["supervisor.max_agents"][0], found["supervisor.max_per_model"][0]), ("bad", "good"))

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
        self.assertEqual(self.one("code__branch_only", "org/portal"), ("good", "org/portal covers portal."))
        state, why = self.one("code__branch_only", "org/apps/, billing")
        self.assertEqual((state, "None of your repos is in org/apps/ yet" in why), ("unsure", True))
        self.assertEqual(self.one("code__branch_only", "org")[0], "bad")
        self.config.write_text(
            self.config.read_text().replace('"portal", "billing"]', '"portal", "billing", "nowhere"]')
        )
        self.assertEqual(self.one("code__branch_only", "billing"), ("good", "Found on GitHub."))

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
