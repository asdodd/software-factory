"""A ticket's own clones, from real git repos."""

import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

from factory import inbox, workspaces
from factory.agent import Runner
from factory.store import read_events, write_record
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

    def test_work_on_a_repo_with_a_target_branch_starts_there(self):
        self.git(self.origin, "checkout", "-q", "-b", "next")
        self.commit("file", "next\n")
        self.git(self.origin, "checkout", "-q", "trunk")
        [clone] = workspaces.make(self.root, "A-1", ["portal"], {"portal": "next", "search": "other"})
        self.assertEqual((clone / "file").read_text(), "next\n")
        self.assertEqual(self.git(clone, "rev-parse", "--abbrev-ref", "origin/HEAD"), "origin/next")
        with self.assertRaisesRegex(ServiceError, "portal could not be cloned for A-2"):
            workspaces.make(self.root, "A-2", ["portal"], {"portal": "gone"})

    def test_a_clone_that_fails_leaves_nothing_behind(self):
        self.origin.rename(self.root / "gone")
        with self.assertRaisesRegex(ServiceError, "portal could not be cloned for A-1"):
            workspaces.make(self.root, "A-1", ["portal"])
        self.assertEqual(list((self.root / "worktrees" / "A-1").iterdir()), [])


class FromAWorktreeTest(RepoCase):
    def test_a_clone_made_from_a_worktree_comes_from_the_same_place(self):
        whole = self.root / "whole"
        self.git(self.root, "clone", "-q", str(self.origin), str(whole))
        self.git(whole, "worktree", "add", "-q", "--detach", str(self.root / "kit"))
        made = self.root / "made"
        workspaces._clone(self.root / "kit", made, "ai/A-1")
        self.assertEqual(self.git(made, "remote", "get-url", "origin"), str(self.origin))

    def test_a_worktree_left_behind_beside_it_is_listed(self):
        whole, kit, left = (self.root / name for name in ("whole", "kit", "left"))
        self.git(self.root, "clone", "-q", str(self.origin), str(whole))
        self.git(whole, "worktree", "add", "-q", "--detach", str(kit))
        self.git(kit, "worktree", "add", "-q", "--detach", str(left))
        self.assertIn(f"seen {left}", workspaces._worktrees(kit, "seen"))


class ReviewChangesTest(RepoCase):
    """A review run whose agent does something to the ticket's clone."""

    def setUp(self):
        super().setUp()
        self.commit(".gitignore", "*.pyc\n")
        self.source = self.root / "repos" / "portal"
        self.git(self.root, "clone", "-q", str(self.origin), str(self.source))
        [self.clone] = workspaces.make(self.root, "A-1", ["portal"])
        self.state = self.root / "state"
        write_record(self.state, "A-1", {"key": "A-1", "started": 0, "heartbeat": 0, "repos": ["portal"]})

    def review(self, does=""):
        script = f"from pathlib import Path\nimport subprocess\nclone = Path({str(self.clone)!r})\n{does}"
        agent = {"first": [sys.executable, "-c", script], "tickets_dir": str(self.root / "tickets")}
        runner = Runner("A-1", self.state, 1, agent, workspace=self.root)
        inbox.enqueue(self.state, "A-1", "review", "The MR is open; review it.")
        with redirect_stdout(StringIO()):
            self.assertTrue(runner.once())
        told = [e["text"] for _, e in inbox.pending(self.state, "A-1") if e["kind"] == "review_changes"]
        logged = [e["changes"] for e in read_events(self.state, 0) if e["kind"] == "review_changes"]
        self.assertEqual((len(told), len(logged)), (1, 1) if told else (0, 0))
        for line in logged[0] if logged else []:
            self.assertIn(line, told[0])
        return logged[0] if logged else []

    def git_in_clone(self, *args):
        who = ["-c", "user.name=a", "-c", "user.email=a@example.com", "-c", "commit.gpgsign=false"]
        return f"subprocess.run(['git', '-C', str(clone), *{[*who, *args]!r}], check=True)\n"

    def test_a_review_that_changes_nothing_is_not_reported(self):
        (self.clone / "file").write_text("unsaved\n")
        (self.clone / "new").write_text("untracked\n")
        self.assertEqual(self.review(self.git_in_clone("status")), [])

    def test_an_edit_is_reported_even_to_a_file_that_was_already_changed(self):
        (self.clone / "file").write_text("unsaved\n")
        [line] = self.review("(clone / 'file').write_text('the review\\n')")
        self.assertIn("worktrees/A-1/portal: changed or untracked file file: was with content", line)
        self.assertEqual((self.clone / "file").read_text(), "the review\n")

    def test_a_new_file_is_reported(self):
        [line] = self.review("(clone / 'probe.py').write_text('x')")
        self.assertIn("changed or untracked file probe.py: was not there", line)

    def test_a_commit_is_reported_with_the_commit_it_was_on(self):
        before = self.git(self.clone, "rev-parse", "HEAD")
        found = self.review(self.git_in_clone("commit", "-q", "--allow-empty", "-m", "review"))
        after = self.git(self.clone, "rev-parse", "HEAD")
        self.assertEqual(
            found,
            [
                f"worktrees/A-1/portal: branch ai/A-1: was {before}, now {after}",
                f"worktrees/A-1/portal: commit checked out: was {before}, now {after}",
            ],
        )

    def test_a_worktree_left_behind_is_reported_and_kept(self):
        left = self.root / "worktrees" / "review-1"
        add = ["git", "-C", str(self.source), "worktree", "add", "-q", "--detach", str(left)]
        [line] = self.review(f"subprocess.run({add!r}, check=True)")
        self.assertIn(f"worktree of {self.source}: {left}: was not there, now listed", line)
        self.assertTrue((left / "file").is_file())

    def test_ignored_files_are_not_a_change(self):
        self.assertEqual(self.review("(clone / 'cache.pyc').write_text('x')"), [])
        self.assertTrue((self.clone / "cache.pyc").is_file())

    def test_a_mode_change_to_a_file_that_was_already_changed_is_reported(self):
        (self.clone / "file").write_text("unsaved\n")
        [line] = self.review("(clone / 'file').chmod(0o755)")
        self.assertIn("and mode 755", line)

    def test_a_split_index_is_still_compared(self):
        self.git(self.clone, "update-index", "--split-index")
        [line] = self.review("(clone / 'probe.py').write_text('x')")
        self.assertIn("changed or untracked file probe.py: was not there", line)

    def test_a_clone_that_cannot_be_compared_is_reported(self):
        [line] = self.review("(clone / '.git' / 'index').write_text('damaged')")
        self.assertIn("worktrees/A-1/portal: could not be compared", line)

    def test_the_notice_stays_for_a_person_who_takes_the_ticket_over(self):
        self.review("(clone / 'probe.py').write_text('x')")
        inbox.drop_own(self.state, "A-1")
        self.assertEqual([e["kind"] for _, e in inbox.pending(self.state, "A-1")], ["review_changes"])

    def test_a_clones_settings_are_not_used(self):
        ran = self.root / "ran"
        self.git(self.clone, "config", "core.fsmonitor", f"touch {ran};")
        self.assertEqual(self.review(), [])
        self.assertFalse(ran.exists())
