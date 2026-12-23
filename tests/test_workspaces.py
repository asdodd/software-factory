"""A ticket's own clones, and the factory's own copy of the kit, from real git repos."""

import subprocess
import tempfile
import unittest
from pathlib import Path

from factory import check, install, workspaces
from factory.driver import hold_awake
from factory.store import write_record
from factory.tracker import ServiceError
from factory.version import edited


class RepoCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.origin = self.root / "origin"
        self.origin.mkdir()
        self.git(self.origin, "init", "-q", "-b", "trunk")
        self.commit("file", "one\n")

    def git(self, repo, *args):
        return subprocess.run(["git", "-C", str(repo), "-c", "user.name=a", "-c", "user.email=a@example.com",
                               "-c", "commit.gpgsign=false", *args], check=True, capture_output=True, text=True
                              ).stdout.strip()

    def commit(self, name, text):
        (self.origin / name).write_text(text)
        self.git(self.origin, "add", ".")
        self.git(self.origin, "commit", "-qm", text)


class WorkspaceTest(RepoCase):
    def setUp(self):
        super().setUp()
        self.git(self.root, "clone", "-q", str(self.origin), str(self.root / "repos" / "portal"))

    def test_each_ticket_gets_a_clone_on_its_own_branch_at_the_newest_commit(self):
        self.git(self.root / "repos" / "portal", "checkout", "-q", "-b", "ai/A-9")
        self.commit("file", "two\n")
        [one] = workspaces.make(self.root, "A-1", ["portal", "search"])
        [two] = workspaces.make(self.root, "A-2", ["portal"])
        self.assertEqual((one / "file").read_text(), "two\n")
        self.assertEqual([self.git(repo, "branch", "--show-current") for repo in (one, two)], ["ai/A-1", "ai/A-2"])
        self.assertEqual(self.git(one, "remote", "get-url", "origin"), str(self.origin))
        self.assertTrue((one / ".git").is_dir())
        self.assertNotIn("ai/A-9", self.git(one, "branch", "-r"))
        self.git(one, "config", "user.name", "changed")
        self.assertNotIn("changed", (two / ".git" / "config").read_text())
        self.assertEqual(sorted(p.name for p in one.parent.iterdir()), ["portal"])

    def test_work_that_was_pushed_is_picked_up_and_a_clone_that_exists_is_left_alone(self):
        self.git(self.origin, "checkout", "-q", "-b", "ai/A-1")
        self.commit("file", "mine\n")
        self.git(self.origin, "checkout", "-q", "trunk")
        [clone] = workspaces.make(self.root, "A-1", ["portal"])
        self.assertEqual((clone / "file").read_text(), "mine\n")
        (clone / "file").write_text("unsaved\n")
        self.assertEqual(workspaces.make(self.root, "A-1", ["portal"]), [])
        self.assertEqual((clone / "file").read_text(), "unsaved\n")

    def test_a_clone_that_fails_leaves_nothing_behind(self):
        self.origin.rename(self.root / "gone")
        with self.assertRaisesRegex(ServiceError, "portal could not be cloned for A-1"):
            workspaces.make(self.root, "A-1", ["portal"])
        self.assertEqual(list((self.root / "worktrees" / "A-1").iterdir()), [])


class InstallTest(RepoCase):
    def setUp(self):
        super().setUp()
        self.kit, self.home = self.root / "kit", self.root / "factory"
        self.git(self.root, "clone", "-q", str(self.origin), str(self.kit))
        self.git(self.root, "clone", "-q", str(self.origin), str(self.kit / "repos" / "portal"))
        (self.kit / "factory.toml").write_text('[supervisor]\nstate_dir = "state"\n')

    def install(self):
        return install.install(self.kit, self.home, "origin/trunk")

    def test_the_copy_changes_only_when_it_is_installed_again(self):
        (self.kit / "file").write_text("half done\n")
        self.install()
        self.assertEqual((self.home / "file").read_text(), "one\n")
        self.assertTrue((self.home / "repos" / "portal" / "file").exists())
        self.commit("file", "two\n")
        self.assertEqual((self.home / "file").read_text(), "one\n")
        (self.home / "factory.toml").write_text('[supervisor]\nstate_dir = "state"\nmax_agents = 3\n')
        self.install()
        self.assertEqual((self.home / "file").read_text(), "two\n")
        self.assertIn("max_agents = 3", (self.home / "factory.toml").read_text())

    def test_it_refuses_a_folder_of_its_own_an_edited_copy_and_a_busy_one(self):
        self.install()
        write_record(self.home / "state", "A-1", {"key": "A-1"})
        with hold_awake(self.home / "state", "A-1", "work"), self.assertRaisesRegex(SystemExit, "A-1 is running"):
            self.install()
        (self.home / "file").write_text("edited\n")
        with self.assertRaisesRegex(SystemExit, "has edited files"):
            self.install()
        with self.assertRaisesRegex(SystemExit, "isn't the factory's own copy"):
            install.install(self.kit, self.kit, "origin/trunk")

    def test_an_edited_copy_is_an_issue_but_a_persons_own_checkout_is_not(self):
        self.install()
        self.assertEqual(list(check.own_copy(self.home)), [])
        for repo, issues in ((self.home, 1), (self.kit, 0)):
            (repo / "file").write_text("edited\n")
            self.assertTrue(edited(repo))
            self.assertEqual(len(list(check.own_copy(repo))), issues)
