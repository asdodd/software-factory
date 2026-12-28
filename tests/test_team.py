"""The team's file: what it may set, and how it stays in private copies."""

import os
import shutil
import subprocess
import tempfile
import unittest
from io import StringIO
from pathlib import Path
from unittest import mock

from factory import check, knobs, local, tab_settings, team, workspaces
from factory.board_tab import Source
from factory.config import load_config
from factory.supervisor import main as supervisor_main
from factory.version import KIT

OWN = """[supervisor]
state_dir = "{state}"
max_agents = 5
[scope]
user = "me"
ignore = ["mine"]
[code]
kind = "github"
branch_only = []
[code.projects]
acme = "org/acme"
[agent.models]
work = "own-model"
"""
SHARED = """[scope]
ignore = ["coverage-bot", "mine"]
[code]
branch_only = ["acme", "elsewhere"]
[supervisor]
max_agents = 2
[agent.models]
review = "team-model"
"""


def git(folder, *args):
    done = subprocess.run(["git", "-C", str(folder), *args], capture_output=True, text=True)
    if done.returncode:
        raise AssertionError(f"git {' '.join(args)}: {done.stderr}")
    return done.stdout.strip()


class Folder(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        self.config = self.dir / "factory.toml"
        self.config.write_text(OWN.format(state=self.dir / "state"))

    def share(self, text):
        (self.dir / team.NAME).write_text(text)


class SettingsTest(Folder):
    def test_with_no_file_the_settings_are_as_before(self):
        before = load_config(self.config)
        self.share("")
        self.assertEqual(load_config(self.config), before)
        self.assertEqual(team.read(self.dir / "nowhere" / "factory.toml"), team.Team({}))

    def test_the_team_wins_and_its_lists_are_added_to_your_own(self):
        self.share(SHARED)
        cfg = load_config(self.config)
        self.assertEqual(cfg["supervisor"]["max_agents"], 2)
        self.assertEqual(cfg["agent"]["models"], {"work": "own-model", "review": "team-model"})
        self.assertEqual(cfg["scope"]["ignore"], ["mine", "coverage-bot"])
        self.assertEqual(cfg["code"]["branch_only"], ["acme"])

    def test_a_list_of_the_team_applies_with_no_table_of_your_own(self):
        self.config.write_text(f'[supervisor]\nstate_dir = "{self.dir / "state"}"\n')
        self.share('[scope]\nignore = ["coverage-bot"]\n')
        self.assertEqual(load_config(self.config)["scope"]["ignore"], ["coverage-bot"])

    def test_every_allowed_setting_is_one_the_factory_has_and_reaches_it(self):
        self.assertEqual({name for name in team.ALLOWED if not name.startswith("limits.")} - set(knobs.KNOBS), set())
        for name, value in (("limits.by", '"tokens"'), ("environments.keep_days", "9"), ("agent.max_reviews", "4")):
            with self.subTest(name):
                table, _, key = name.rpartition(".")
                self.share(f"[{table}]\n{key} = {value}\n")
                found = load_config(self.config)
                for part in name.split("."):
                    found = found[part]
                self.assertEqual(found, value.strip('"') if '"' in value else int(value))

    def test_what_it_may_not_set_is_left_out_and_named(self):
        before = load_config(self.config)
        for text, named in (
            ('[agent]\nfirst = ["rm"]\n', "agent.first"),
            ('[code]\nurl = "https://elsewhere.example"\n', "code.url"),
            ('[scope]\npeople = ["someone"]\n', "scope.people"),
            ('[limits]\ncommand = ["run"]\n', "limits.command"),
            ('[tickets]\ntoken_env = "X"\n', "tickets"),
            ('[supervisor]\nmax_agents = "two"\n', "supervisor.max_agents"),
            ("[supervisor]\nmax_agents = 0\n", "supervisor.max_agents"),
            ("supervisor = 3\n", "supervisor"),
        ):
            with self.subTest(text):
                self.share(text)
                self.assertEqual(load_config(self.config), before)
                [problem] = team.read(self.config).problems
                self.assertIn(named, problem)

    def test_a_broken_file_is_named_on_the_board_and_stops_nothing(self):
        before = load_config(self.config)
        (self.dir / team.NAME).write_bytes(b"\xff[")
        self.assertEqual(load_config(self.config), before)
        with mock.patch.object(check, "_guard", return_value=[]), mock.patch.object(check, "_hooks_off", lambda: []):
            found = [one for one in check.find(self.config) if team.NAME in one["text"]]
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["stops"], [])
        self.assertTrue(check.warning(found[0]))
        with mock.patch("sys.stdout", new_callable=StringIO) as out:
            supervisor_main(["--config", str(self.config), "halt"])
        self.assertIn('"all": true', out.getvalue())

    def test_the_settings_page_says_what_the_team_set(self):
        self.share(SHARED)
        page = tab_settings.view(Source(str(self.config), self.dir, self.dir, self.dir), 0)
        row = page.split('data-name="supervisor.max_agents"')[1].split("</tr>")[0]
        self.assertIn('value="2"', row)
        self.assertIn("disabled", row)
        self.assertIn("Set by the team", row)
        row = page.split('data-name="scope.ignore"')[1].split("</tr>")[0]
        self.assertIn(">mine</textarea>", row)
        self.assertIn("Also from the team: coverage-bot, mine.", row)
        self.assertNotIn("disabled", row)

    def test_a_setting_of_the_team_is_not_saved_to_your_file(self):
        self.share(SHARED)
        with self.assertRaisesRegex(SystemExit, "set by the team"):
            knobs.command(str(self.config), '{"supervisor.max_agents": 4}')
        self.assertIn("max_agents = 5", self.config.read_text())


class CopiesTest(Folder):
    """A public repo, a team's private copy of it, and two factories that run from the copy."""

    def setUp(self):
        super().setUp()
        env = {"GIT_CONFIG_GLOBAL": str(self.dir / "gitconfig"), "GIT_CONFIG_NOSYSTEM": "1"}
        patch = mock.patch.dict(os.environ, env)
        patch.start()
        self.addCleanup(patch.stop)
        (self.dir / "gitconfig").write_text("[user]\nname = t\nemail = t@example.com\n[init]\ndefaultBranch = main\n")
        self.public, self.copy = self.dir / "public.git", self.dir / "copy.git"
        for bare in (self.public, self.copy):
            git(self.dir, "init", "-q", "--bare", str(bare))
        self.kit_work = self.clone(self.public, "kit")
        self.commit(self.kit_work, "README.md", "one\n")
        git(self.kit_work, "push", "-q", str(self.copy), "main")
        work = self.clone(self.copy, "work")
        self.commit(work, team.NAME, "[supervisor]\nmax_agents = 2\n")
        self.first, self.second = self.clone(self.copy, "first"), self.clone(self.copy, "second")
        git(self.first, "remote", "add", "upstream", str(self.public))

    def clone(self, source, name):
        git(self.dir, "clone", "-q", str(source), str(self.dir / name))
        return self.dir / name

    def commit(self, repo, name, text):
        (repo / name).write_text(text)
        git(repo, "add", name)
        git(repo, "commit", "-qm", name)
        git(repo, "push", "-q", "origin", "HEAD:main")

    def update(self, kit, unhealthy=""):
        factory = local.Local(self.config)
        with (
            mock.patch.object(local, "KIT", kit),
            mock.patch.object(factory, "down"),
            mock.patch.object(factory, "_start_anew", return_value=(0, "")),
            mock.patch.object(factory, "_unhealthy", side_effect=[unhealthy, ""]),
            mock.patch("sys.stdout", new_callable=StringIO),
        ):
            factory.update()

    def value_in(self, kit):
        shutil.copy(self.config, kit / "factory.toml")
        return load_config(kit / "factory.toml")["supervisor"]["max_agents"]

    def test_the_kits_updates_merge_and_reach_every_factory_with_the_teams_file(self):
        self.commit(self.kit_work, "new.py", "x = 1\n")
        self.update(self.first)
        self.assertTrue((self.first / "new.py").exists())
        self.update(self.second)
        self.assertTrue((self.second / "new.py").exists())
        self.assertEqual((self.value_in(self.first), self.value_in(self.second)), (2, 2))

    def test_an_update_that_does_not_merge_is_undone_and_said(self):
        work = self.dir / "work"
        self.commit(work, "README.md", "the team's own\n")
        self.commit(self.kit_work, "README.md", "the kit's\n")
        with self.assertRaisesRegex(SystemExit, "don't merge"):
            self.update(self.first)
        self.assertEqual((self.first / "README.md").read_text(), "the team's own\n")
        self.assertEqual(git(self.first, "status", "--porcelain", "--untracked-files=no"), "")

    def test_a_version_that_does_not_come_up_is_not_pushed_or_tried_again(self):
        self.commit(self.kit_work, "new.py", "x = 1\n")
        before = git(self.copy, "rev-parse", "main")
        with self.assertRaisesRegex(SystemExit, "isn't tried again"):
            self.update(self.first, unhealthy="broken")
        self.assertEqual(git(self.copy, "rev-parse", "main"), before)
        self.assertFalse((self.first / "new.py").exists())
        with self.assertRaisesRegex(SystemExit, "still that one"):
            self.update(self.first)

    def test_a_refused_push_is_undone(self):
        self.commit(self.kit_work, "new.py", "x = 1\n")
        hook = self.copy / "hooks" / "pre-receive"
        hook.write_text("#!/bin/sh\nexit 1\n")
        hook.chmod(0o755)
        with self.assertRaisesRegex(SystemExit, "could not be pushed"):
            self.update(self.first)
        self.assertFalse((self.first / "new.py").exists())

    def test_the_hook_lets_the_file_go_to_origin_only(self):
        self.assertEqual(team.install_hook(self.first), "")
        self.commit(self.first, "more.txt", "more\n")
        refused = subprocess.run(
            ["git", "-C", str(self.first), "push", "upstream", "HEAD:topic"], capture_output=True, text=True
        )
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("only goes to your private copy", refused.stderr)
        self.assertNotIn("topic", git(self.public, "branch", "--list"))
        git(self.first, "fetch", "-q", "upstream")
        git(self.first, "checkout", "-q", "-b", "clean", "upstream/main")
        git(self.first, "push", "-q", "upstream", "HEAD:clean")

    def test_the_file_taken_out_again_is_still_in_the_history_that_is_refused(self):
        git(self.first, "rm", "-q", team.NAME)
        git(self.first, "commit", "-qm", "take it out")
        head = git(self.first, "rev-parse", "HEAD")
        pushed = f"refs/heads/main {head} refs/heads/main {'0' * 40}\n"
        self.assertTrue(team.refusal(self.first, str(self.public), pushed))
        self.assertEqual(team.refusal(self.first, str(self.copy), pushed), "")
        public = "git@github.com:asdodd/software-factory.git"
        git(self.first, "remote", "set-url", "origin", public)
        self.assertTrue(team.refusal(self.first, public, pushed))

    def test_a_hook_whose_kit_is_gone_refuses_the_push(self):
        with mock.patch.object(team, "__file__", str(self.dir / "moved" / "team.py")):
            self.assertEqual(team.install_hook(self.first), "")
        self.commit_here(self.first, "more.txt")
        refused = subprocess.run(["git", "-C", str(self.first), "push", "origin"], capture_output=True, text=True)
        self.assertNotEqual(refused.returncode, 0)
        hook = self.first / ".git" / "hooks" / "pre-push"
        self.assertIn(f"Delete {hook}", refused.stderr)
        hook.unlink()
        git(self.first, "push", "-q", "origin")

    def commit_here(self, repo, name):
        (repo / name).write_text(name)
        git(repo, "add", name)
        git(repo, "commit", "-qm", name)

    def test_your_own_hook_stays(self):
        hook = self.first / ".git" / "hooks" / "pre-push"
        hook.write_text("#!/bin/sh\n")
        self.assertIn("is yours", team.install_hook(self.first))
        self.assertEqual(hook.read_text(), "#!/bin/sh\n")

    def test_a_tickets_clone_of_a_private_copy_gets_the_hook(self):
        root = self.dir / "root"
        (root / "repos").mkdir(parents=True)
        git(root, "clone", "-q", str(self.copy), "repos/copy")
        [made] = workspaces.make(root, "A-1", ["copy"])
        self.assertIn(team.MARK, (made / ".git" / "hooks" / "pre-push").read_text())


class PublicRepoTest(Folder):
    def test_the_public_repo_does_not_hold_the_file(self):
        self.assertFalse(team.refused_in_ci(KIT, os.environ.get("GITHUB_REPOSITORY", "")))

    def test_the_check_refuses_it_in_the_public_repo_only(self):
        git(self.dir, "init", "-q")
        self.share("")
        git(self.dir, "add", team.NAME)
        self.assertTrue(team.refused_in_ci(self.dir, team.PUBLIC))
        self.assertFalse(team.refused_in_ci(self.dir, "a-team/private-copy"))


if __name__ == "__main__":
    unittest.main()
