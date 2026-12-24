"""A ticket's own clones, from real git repos."""

import subprocess
import tempfile
import unittest
from pathlib import Path

from factory import workspaces
from factory.tracker import ServiceError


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
        return subprocess.run(
            [
                "git",
                "-C",
                str(repo),
                "-c",
                "user.name=a",
                "-c",
                "user.email=a@example.com",
                "-c",
                "commit.gpgsign=false",
                *args,
            ],
            check=True,
            capture_output=True,
            text=True,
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
