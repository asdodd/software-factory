"""A team's shared settings under factory.toml: the order of the values, locks, a broken file and what is ignored."""

import json
import os
import subprocess
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from factory import knobs, repo_import, services, tab_settings, team, team_look
from factory.board_tab import Source
from factory.config import load_config, team_stamp
from factory.hook import FACTORY_RUN
from factory.store import team_path

TEAM = """
[code]
kind = "gitlab"
url = "https://gitlab.example.com"
branch_only = ["vendor"]

[code.projects]
portal = "acme/portal"
vendor = "partner/vendor"

[code.targets]
portal = "release/2"

[scope]
repos = ["portal", "vendor"]

[agent.models]
work = "team-model"
review = "team-review"

[locked]
settings = ["agent.models.review"]
"""


class TeamTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.config, self.file = self.folder / "factory.toml", self.folder / "team.toml"
        patched = mock.patch.dict(os.environ)
        patched.start()
        self.addCleanup(patched.stop)
        os.environ.pop(FACTORY_RUN, None)
        self.file.write_text(TEAM)
        self.own()

    def own(self, more="", team_table='file = "team.toml"'):
        self.config.write_text(
            f'[supervisor]\nstate_dir = "{self.folder / "state"}"\ncontrol_dir = "{self.folder}"\n'
            f'[scope]\nuser = "ann"\n[team]\n{team_table}\n{more}'
        )

    def used(self):
        team_look.tend(self.config)
        return load_config(self.config)

    def kept(self):
        return team.read(self.folder)

    def set(self, **changes):
        return knobs.command(str(self.config), json.dumps({k.replace("__", "."): v for k, v in changes.items()}))

    def test_what_the_team_sets_holds_whatever_the_person_set(self):
        self.own(
            '[agent.models]\nwork = "mine"\nplan = "my-planner"\n[code]\nkind = "github"\nbranch_only = []\n'
            '[code.targets]\nportal = "main"\nweb = "main"\n[code.projects]\nportal = "me/fork"\nweb = "me/web"\n'
        )
        cfg = self.used()
        models = {"work": "team-model", "review": "team-review", "plan": "my-planner"}
        self.assertEqual(cfg["agent"]["models"], models)
        self.assertEqual((cfg["code"]["kind"], cfg["code"]["url"]), ("gitlab", "https://gitlab.example.com"))
        self.assertEqual(services.targets(cfg), {"portal": "release/2"})
        self.assertEqual(services.branch_only(cfg), ["vendor"])
        self.assertEqual(cfg["code"]["projects"]["portal"], "acme/portal")
        self.assertEqual(cfg["scope"], {"user": "ann", "repos": ["portal", "vendor"], "projects": ["portal", "vendor"]})

    def test_a_person_cannot_change_what_the_team_sets_and_can_change_the_rest(self):
        self.used()
        before = self.config.read_text()
        for name, value in (
            ("agent__models__work", "mine"),
            ("code__targets", "portal: main"),
            ("code__branch_only", ""),
            ("scope__repos", "portal, web=me/web"),
            ("scope__repos", "portal=me/fork, vendor"),
        ):
            with self.subTest(name, value=value), self.assertRaisesRegex(SystemExit, "is locked by your team"):
                self.set(**{name: value})
        self.assertEqual(self.config.read_text(), before)
        self.set(agent__models__plan="my-planner")
        self.assertEqual(load_config(self.config)["agent"]["models"]["plan"], "my-planner")

    def test_a_path_the_team_gives_is_locked_when_the_list_of_repos_is_not(self):
        self.file.write_text('[code.projects]\nportal = "acme/portal"\n')
        self.own('[code]\nkind = "github"\n')
        self.used()
        with self.assertRaisesRegex(SystemExit, "locked by your team"):
            self.set(scope__repos="portal=me/fork")
        self.set(scope__repos="portal, web=me/web")
        self.assertEqual(load_config(self.config)["code"]["projects"], {"portal": "acme/portal", "web": "me/web"})

    def test_a_setting_the_team_only_names_stays_as_the_person_has_it(self):
        self.file.write_text('[locked]\nsettings = ["agent.models.review"]\n')
        self.own('[agent.models]\nreview = "mine"\n')
        self.assertEqual(self.used()["agent"]["models"]["review"], "mine")
        with self.assertRaisesRegex(SystemExit, "Review Model is locked by your team"):
            self.set(agent__models__review="other")

    def test_a_persons_other_ticket_tool_gets_no_address_of_the_teams(self):
        self.file.write_text(TEAM + '[tickets]\nurl = "https://gitlab.example.com"\nissues = "acme/tickets"\n')
        self.own('[tickets]\nkind = "jira"\nurl = "https://jira.example.com"\n')
        self.assertEqual(self.used()["tickets"], {"kind": "jira", "url": "https://jira.example.com"})
        self.set(tickets__url="https://jira2.example.com")
        self.assertEqual(load_config(self.config)["tickets"]["url"], "https://jira2.example.com")

    def test_what_a_team_does_not_share_is_ignored_and_named(self):
        self.file.write_text(
            TEAM
            + '[launcher]\nstart = ["rm"]\n[supervisor]\nmax_agents = 9\n'
            + '[tickets]\ntoken_env = "STOLEN"\n[agent]\nfirst = ["sh"]\n'
        )
        self.file.write_text(
            self.file.read_text().replace('"agent.models.review"', '"agent.models.review", "scope.user"')
        )
        cfg = self.used()
        self.assertEqual(cfg["supervisor"]["max_agents"], 1)
        self.assertNotIn("token_env", cfg.get("tickets", {}))
        self.assertNotIn("rm", cfg["launcher"]["start"])
        self.assertEqual(
            sorted(self.kept()["ignored"]),
            [
                "agent.first",
                "launcher.start",
                "locked.settings: scope.user",
                "supervisor.max_agents",
                "tickets.token_env",
            ],
        )

    def test_a_broken_file_leaves_the_last_good_copy_in_use(self):
        self.used()
        for broken in ("[agent.models\n", '[agent.models]\nwork = "--dangerously"\n', "[scope]\nrepos = 3\n"):
            with self.subTest(broken):
                self.file.write_text(broken)
                self.assertEqual(self.used()["agent"]["models"]["work"], "team-model")
                self.assertTrue(self.kept()["error"])
        self.file.unlink()
        self.assertEqual(self.used()["agent"]["models"]["work"], "team-model")
        self.assertEqual(self.kept()["error"], "there is no such file")
        self.file.write_text(TEAM)
        self.used()
        self.assertEqual(self.kept()["error"], "")

    def test_a_new_version_is_taken_up_and_says_what_changed(self):
        self.used()
        self.assertFalse(team_look.tend(self.config))
        before = team_stamp(self.config)
        self.file.write_text(TEAM.replace('"team-model"', '"newer-model"'))
        os.utime(team_path(self.folder), ns=(before - 1, before - 1))
        self.assertTrue(team_look.tend(self.config))
        self.assertEqual(self.kept()["changed"], ["Build Model: team-model is now newer-model."])
        self.assertNotEqual(team_stamp(self.config), before - 1)

    def test_an_agents_run_takes_up_nothing(self):
        os.environ[FACTORY_RUN] = "1"
        self.assertFalse(team_look.tend(self.config))
        self.assertEqual(self.kept(), {})

    def test_the_copy_of_another_file_is_not_used(self):
        self.used()
        self.own(team_table='file = "other.toml"')
        self.assertNotIn("models", load_config(self.config).get("agent", {}))

    def test_the_file_can_be_in_a_git_repo_which_is_only_read(self):
        repo = self.folder / "settings"

        def git(*args):
            subprocess.run(
                ["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@example.com", *args], check=True
            )

        repo.mkdir()
        git("init", "-q", "-b", "main")
        (repo / "factory-team.toml").write_text(TEAM)
        git("add", ".")
        git("commit", "-qm", "team")
        self.own(team_table=f'repo = "file://{repo}"\nfile = "factory-team.toml"')
        self.assertEqual(self.used()["agent"]["models"]["work"], "team-model")
        refs = subprocess.run(["git", "-C", repo, "for-each-ref"], capture_output=True, text=True).stdout
        self.assertFalse(team_look.tend(self.config))
        (repo / "factory-team.toml").write_text(TEAM.replace('"team-model"', '"newer-model"'))
        git("commit", "-qam", "newer")
        self.assertEqual(self.used()["agent"]["models"]["work"], "newer-model")
        self.assertIn("refs/heads/main", refs)
        self.own(team_table=f'repo = "file://{repo}-gone"\nfile = "factory-team.toml"')
        self.used()
        self.assertIn("git can't read it", self.kept()["error"])

    def test_an_export_holds_no_token_username_or_path_of_this_computer(self):
        self.file.write_text("")
        self.own(
            '[code]\nkind = "gitlab"\nurl = "https://gitlab.example.com"\ntoken_env = "MY_TOKEN"\n'
            '[code.projects]\nportal = "acme/portal"\n[tickets]\nkind = "file"\npath = "/home/ann/tickets.json"\n'
            '[agent.models]\nwork = "model-a"\n[locked]\nsettings = ["agent.models.work", "supervisor.max_agents"]\n'
        )
        text, left = team_look.export(self.config)
        self.assertEqual(left, ["tickets.kind"])
        for private in ("ann", "MY_TOKEN", "tickets.json", "max_agents"):
            self.assertNotIn(private, text)
        settings, ignored = team_look.parse(text)
        self.assertEqual(ignored, [])
        self.assertEqual(settings["code"]["projects"], {"portal": "acme/portal"})
        self.assertEqual(settings["locked"]["settings"], ["agent.models.work"])

    def test_settings_shows_whose_each_value_is_and_what_is_ignored(self):
        self.file.write_text(TEAM + "[supervisor]\nmax_agents = 9\n")
        self.own('[agent.models]\nwork = "mine"\nplan = "my-planner"\n')
        page = tab_settings.view(Source(str(self.config), self.folder / "state", self.folder, self.folder), 0)

        def row(name):
            return page.split(f'data-name="{name}"', 1)[1].split("</tr>", 1)[0]

        for name in ("agent.models.work", "agent.models.review", "scope.repos"):
            self.assertIn('data-origin="team">Team', row(name))
            self.assertIn("Locked by your team.", row(name))
            self.assertIn(f'name="{name}" disabled', row(name))
        self.assertIn("Your own value in factory.toml isn't used.", row("agent.models.work"))
        self.assertNotIn("isn't used", row("agent.models.review"))
        self.assertIn('data-origin="yours">Yours', row("agent.models.plan"))
        self.assertNotIn('name="agent.models.plan" disabled', page)
        self.assertNotIn("names what isn't a setting", page)
        self.assertIn("Ignored in the team file", page)
        self.assertIn("<code>supervisor.max_agents</code>", page)

    def test_an_import_copies_no_list_of_the_teams_that_stays_as_it_is(self):
        self.used()
        rows = [{"name": "portal", "path": "acme/portal", "use": "use"}]
        said = repo_import.command(str(self.config), json.dumps({"repos": rows}))
        own = tomllib.loads(self.config.read_text())
        self.assertNotIn("repos", own["scope"])
        self.assertNotIn("projects", own["scope"])
        self.assertNotIn("code", own)
        self.assertNotIn("your own", said)

    def test_an_export_leaves_out_what_only_the_team_sets(self):
        self.own('[agent.models]\nwork = "mine"\n')
        self.used()
        text, _ = team_look.export(self.config)
        self.assertEqual(team_look.parse(text)[0], {"agent": {"models": {"work": "mine"}}})

    def test_importing_repos_cannot_change_the_teams_list(self):
        self.used()
        rows = [{"name": "web", "path": "acme/web", "use": "use"}]
        with self.assertRaisesRegex(SystemExit, "Repos is locked by your team"):
            repo_import.command(str(self.config), json.dumps({"repos": rows}))


if __name__ == "__main__":
    unittest.main()
