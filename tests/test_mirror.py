"""Conflicts of branches without an MR, from real git repos."""

import subprocess
import tempfile
import unittest
from pathlib import Path

from factory import mirror
from factory.tracker import ServiceError


class MirrorTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.origin, self.clone, self.home = root / "origin", root / "repos" / "portal", root / "mirror.git"
        self.origin.mkdir()
        self.git(self.origin, "init", "-q", "-b", "trunk")
        self.commit("file", "one\n")
        self.git(root, "clone", "-q", str(self.origin), str(self.clone))
        self.git(self.origin, "checkout", "-q", "-b", "ai/A-1")
        self.commit("file", "two\n")
        self.git(self.origin, "checkout", "-q", "trunk")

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
        ).stdout

    def commit(self, name, text):
        (self.origin / name).write_text(text)
        self.git(self.origin, "add", ".")
        self.git(self.origin, "commit", "-qm", text)

    def check(self):
        return mirror.conflict(self.home, self.clone, "ai/A-1")

    def test_a_worktree_is_checked_like_the_clone_it_was_made_from(self):
        self.commit("file", "three\n")
        self.git(self.clone, "worktree", "add", "-q", "--detach", str(self.clone.parent / "kit"))
        self.clone = self.clone.parent / "kit"
        self.assertIs(self.check(), True)

    def test_a_branch_conflicts_only_while_the_default_branch_changed_the_same_lines(self):
        self.assertIs(self.check(), False)
        self.commit("other", "x\n")
        self.assertIs(self.check(), False)
        self.commit("file", "three\n")
        self.assertIs(self.check(), True)
        self.git(self.origin, "checkout", "-q", "ai/A-1")
        self.git(self.origin, "reset", "-q", "--hard", "trunk")
        self.commit("file", "four\n")
        self.git(self.origin, "checkout", "-q", "trunk")
        self.assertIs(self.check(), False)

    def test_a_target_branch_is_what_counts_when_one_is_set(self):
        self.git(self.origin, "checkout", "-q", "-b", "next")
        self.commit("file", "three\n")
        self.git(self.origin, "checkout", "-q", "trunk")
        self.assertIs(self.check(), False)
        self.assertIs(mirror.conflict(self.home, self.clone, "ai/A-1", "next"), True)

    def test_the_clone_is_left_alone_and_its_settings_run_nothing(self):
        ran = self.clone.parent / "ran"
        self.git(self.clone, "config", "core.fsmonitor", f"touch {ran}")
        self.git(self.clone, "config", "remote.origin.uploadpack", f"touch {ran}; git-upload-pack")
        before = sorted((p, p.stat().st_mtime_ns) for p in (self.clone / ".git").rglob("*"))
        self.assertIs(self.check(), False)
        self.assertEqual(sorted((p, p.stat().st_mtime_ns) for p in (self.clone / ".git").rglob("*")), before)
        self.assertFalse(ran.exists())

    def test_a_repo_that_is_not_cloned_is_not_checked_and_a_missing_branch_is_an_error(self):
        self.assertIsNone(mirror.conflict(self.home, self.clone.parent / "search", "ai/A-1"))
        with self.assertRaisesRegex(ServiceError, "Git could not check portal ai/A-2 for conflicts"):
            mirror.conflict(self.home, self.clone, "ai/A-2")
