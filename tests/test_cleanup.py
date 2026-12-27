"""Clean Up, on real git repos: what it deletes, and each reason it has to keep something."""

import json
import shutil
from pathlib import Path
from unittest import mock

from factory import cleanup, store, workspaces
from factory.store import Finished, computer
from factory.tracker import FileTracker
from tests.test_workspaces import RepoCase

KEY = "portal-7"
BRANCH = f"ai/{KEY}"


class CleanUpCase(RepoCase):
    def setUp(self):
        super().setUp()
        self.git(self.origin, "config", "receive.denyCurrentBranch", "refuse")
        (self.root / "repos").mkdir()
        (self.origin / ".gitignore").write_text(".env\nbuild/\nvenv/\n")
        self.git(self.origin, "add", ".")
        self.git(self.origin, "commit", "-qm", "ignore")
        self.source = self.root / "repos" / "portal"
        self.git(self.root, "clone", "-q", str(self.origin), str(self.source))
        [self.clone] = workspaces.make(self.root, KEY, ["portal"])
        self.tickets, self.state = self.root / "tickets", self.root / "state"
        (self.tickets / KEY).mkdir(parents=True)
        self.tracker = self.root / "tracker.json"
        self.mrs = []
        self.save_mrs()

    def save_mrs(self):
        self.tracker.write_text(json.dumps({"tickets": {KEY: {"repo": "portal", "closed": True, "mrs": self.mrs}}}))

    def work(self, name="work", repo=None, push=True, branch=BRANCH):
        repo = repo or self.clone
        (repo / name).write_text(f"{name}\n")
        self.git(repo, "add", name)
        self.git(repo, "commit", "-qm", name)
        if push:
            self.git(repo, "push", "-q", "origin", f"HEAD:refs/heads/{branch}")
        return self.git(repo, "rev-parse", "HEAD")

    def mr(self, sha, state="merged", base="trunk", branch=BRANCH, merge_sha=""):
        number = len(self.mrs) + 1
        self.mrs.append({
            "repo": "portal",
            "number": number,
            "sha": sha,
            "state": state,
            "base": base,
            "branch": branch,
            "merge_sha": merge_sha,
        })
        self.git(self.origin, "update-ref", f"refs/pull/{number}/head", sha)
        self.save_mrs()

    def merge(self, how, source=BRANCH, into="trunk"):
        """Merge on the host, as its merge button does. Returns the commit that made."""
        self.git(self.origin, "checkout", "-q", into)
        if how == "merge":
            self.git(self.origin, "merge", "-q", "--no-ff", "-m", "merge", source)
        elif how == "squash":
            self.git(self.origin, "merge", "-q", "--squash", source)
            self.git(self.origin, "commit", "-qm", "squash")
        else:
            start = self.git(self.origin, "merge-base", into, source)
            self.git(self.origin, "cherry-pick", "--allow-empty", f"{start}..{source}")
        made = self.git(self.origin, "rev-parse", "HEAD")
        self.git(self.origin, "checkout", "-q", "trunk")
        return made

    def merged_work(self, how="merge"):
        sha = self.work()
        self.mr(sha, merge_sha=self.merge(how))
        return sha

    def task(self):
        return Finished(
            key=KEY,
            at=0,
            reason="merged and closed",
            url="",
            title="",
            priority="",
            rank=0,
            repos=["portal"],
            branch=BRANCH,
            mrs={},
        )

    def clean(self, task=None):
        return cleanup.clean_up(self.tickets, self.state, task or self.task(), FileTracker(self.tracker))

    def on_host(self, branch=BRANCH):
        return bool(self.git(self.origin, "branch", "--list", branch))

    def why(self, result, what=None):
        what = what or str(self.clone)
        return next((kept["why"] for kept in result.kept if kept["what"] == what), "")

    def assert_kept(self, words):
        result = self.clean()
        self.assertIn(words, self.why(result))
        self.assertTrue(self.clone.is_dir())
        return result


class DeletesTest(CleanUpCase):
    def test_everything_goes_after_a_merge_commit_a_squash_or_a_rebase(self):
        for how in ("merge", "squash", "rebase"):
            with self.subTest(how):
                if not self.clone.exists():
                    self.doCleanups()
                    self.setUp()
                self.merged_work(how)
                self.git(self.source, "fetch", "-q", "origin")
                self.git(self.source, "branch", BRANCH, f"origin/{BRANCH}")
                result = self.clean()
                self.assertEqual(result.kept, [])
                self.assertFalse((self.root / "worktrees" / KEY).exists())
                self.assertFalse((self.tickets / KEY).exists())
                self.assertFalse(self.on_host())
                self.assertEqual(self.git(self.source, "branch", "--list", BRANCH), "")

    def test_work_that_reached_the_target_branch_is_safe_whatever_that_is_called(self):
        self.git(self.origin, "branch", "ai/next", "trunk")
        sha = self.work()
        self.mr(sha, base="ai/next", merge_sha=self.merge("squash", into="ai/next"))
        self.assertIn("ai/next", self.why(self.clean()))
        host = FileTracker(self.tracker)
        result = cleanup.clean_up(self.tickets, self.state, self.task(), host, {"portal": "ai/next"})
        self.assertEqual(result.kept, [])
        self.assertFalse(self.clone.exists())
        self.assertTrue(self.on_host("ai/next"))

    def test_a_merged_branch_the_host_already_deleted_is_still_safe(self):
        self.merged_work("squash")
        self.git(self.origin, "branch", "-qD", BRANCH)
        self.assertEqual(self.clean().kept, [])

    def test_ignored_builds_and_dependencies_do_not_keep_a_clone(self):
        self.merged_work()
        for folder in ("build", "venv/lib"):
            (self.clone / folder).mkdir(parents=True)
        (self.clone / "build" / "out.o").write_text("x")
        (self.clone / "venv" / "pyvenv.cfg").write_text("x")
        (self.clone / "venv" / "lib" / "cacert.pem").write_text("x")
        self.assertEqual(self.clean().kept, [])

    def test_pressing_it_again_is_safe_and_finishes_what_stopped_half_way(self):
        self.merged_work()
        task = self.task()
        with mock.patch.object(shutil, "rmtree", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.clean(task)
        saved = store.read_cleanup(self.state, KEY)
        self.assertEqual(self.clean(saved).kept, [])
        self.assertFalse((self.root / "worktrees" / KEY).exists())
        self.assertEqual(self.clean(saved).deleted, [])

    def test_the_agents_points_are_saved_before_the_folder_goes(self):
        self.merged_work()
        (self.tickets / KEY / "CLEANUP.md").write_text("- Turn the flag off.\n")
        self.clean()
        self.assertEqual(store.read_cleanup(self.state, KEY)["todo"], ["Turn the flag off."])

    def test_another_computers_clones_are_named_and_the_rest_is_done(self):
        self.merged_work()
        task = self.task()
        task["clones"] = {computer(): str(self.root), "elsewhere": "/srv/kit"}
        result = self.clean(task)
        self.assertEqual(
            result.kept,
            [{"what": f"/srv/kit/worktrees/{KEY}", "computer": "elsewhere", "why": cleanup.OTHER_COMPUTER}],
        )
        self.assertFalse(self.clone.exists())


class KeepsTest(CleanUpCase):
    def setUp(self):
        super().setUp()
        self.merged_work()

    def test_uncommitted_changes(self):
        (self.clone / "work").write_text("changed\n")
        self.assert_kept("uncommitted or untracked")

    def test_untracked_files(self):
        (self.clone / "new").write_text("x")
        self.assert_kept("uncommitted or untracked")

    def test_a_file_git_was_told_not_to_watch(self):
        self.git(self.clone, "update-index", "--assume-unchanged", "work")
        (self.clone / "work").write_text("changed\n")
        self.assert_kept("not to watch")

    def test_a_stash(self):
        (self.clone / "work").write_text("changed\n")
        self.git(self.clone, "-c", "user.name=a", "-c", "user.email=a@b", "stash", "-q")
        self.assert_kept("has a stash")

    def test_a_commit_on_no_merged_mr(self):
        self.work("more", push=False)
        self.assert_kept("on no merged MR")

    def test_a_commit_on_another_branch(self):
        self.git(self.clone, "checkout", "-qb", "scratch")
        self.work("more", push=False)
        self.git(self.clone, "checkout", "-q", BRANCH)
        self.assert_kept("on no merged MR")

    def test_a_detached_commit(self):
        self.git(self.clone, "checkout", "-q", "--detach")
        self.work("more", push=False)
        self.assert_kept("on no merged MR")

    def test_a_commit_only_a_remote_tracking_ref_still_holds(self):
        self.work("more")
        self.git(self.clone, "checkout", "-q", "--detach", "HEAD~1")
        self.git(self.clone, "branch", "-qD", BRANCH)
        self.git(self.origin, "branch", "-qD", BRANCH)
        self.assert_kept("on no merged MR")

    def fetch_anothers_branch(self):
        self.git(self.origin, "checkout", "-qb", "feature")
        self.commit("theirs", "theirs\n")
        self.git(self.origin, "checkout", "-q", "trunk")
        self.git(self.clone, "fetch", "-q", "origin")
        return self.git(self.origin, "rev-parse", "feature")

    def test_not_for_another_branch_the_host_still_has(self):
        self.fetch_anothers_branch()
        self.assertEqual(self.why(self.clean()), "")

    def test_not_for_another_branch_merged_and_deleted_since(self):
        self.mr(self.fetch_anothers_branch(), branch="feature")
        self.merge("squash", "feature")
        self.git(self.origin, "branch", "-qD", "feature")
        self.assertEqual(self.why(self.clean()), "")

    def test_an_ignored_file_of_a_persons_own(self):
        (self.clone / ".env").write_text("TOKEN=1")
        self.assert_kept("looks like a person's own, .env")

    def test_a_repository_inside(self):
        (self.clone / "build").mkdir()
        self.git(self.clone / "build", "init", "-q", "inner")
        self.assert_kept("repository inside")

    def test_another_worktree(self):
        self.git(self.clone, "worktree", "add", "-q", "--detach", str(self.root / "other"))
        self.assert_kept("another worktree")

    def test_reading_a_clone_never_runs_its_fsmonitor(self):
        ran = self.root / "ran"
        hook = self.root / "hook.sh"
        hook.write_text(f"#!/bin/sh\ntouch {ran}\n")
        hook.chmod(0o755)
        self.git(self.clone, "config", "core.fsmonitor", str(hook))
        self.clean()
        self.assertFalse(ran.exists())

    def test_a_clone_reached_through_a_link(self):
        real = self.root / "real"
        self.clone.rename(real)
        self.clone.symlink_to(real)
        result = self.clean()
        self.assertIn("link", self.why(result))
        self.assertTrue((real / "work").exists())

    def test_a_ticket_folder_that_is_a_link(self):
        real = self.root / "real"
        (self.tickets / KEY).rename(real)
        (self.tickets / KEY).symlink_to(real)
        (real / "note").write_text("x")
        self.assertIn("link", self.why(self.clean(), str(self.tickets / KEY)))
        self.assertTrue((real / "note").exists())

    def test_a_host_branch_that_moved_on(self):
        self.git(self.origin, "checkout", "-q", BRANCH)
        self.commit("later", "later\n")
        self.git(self.origin, "checkout", "-q", "trunk")
        result = self.clean()
        self.assertIn("moved on", self.why(result, f"branch {BRANCH} in portal"))
        self.assertTrue(self.on_host())

    def test_a_host_branch_with_an_open_mr(self):
        self.mr(self.git(self.origin, "rev-parse", BRANCH), state="open")
        self.assertIn("open MR", self.why(self.clean(), f"branch {BRANCH} in portal"))
        self.assertTrue(self.on_host())

    def test_a_host_branch_that_never_had_an_mr(self):
        self.git(self.origin, "branch", f"{BRANCH}-1", "trunk")
        self.assertIn("never had an MR", self.why(self.clean(), f"branch {BRANCH}-1 in portal"))
        self.assertTrue(self.on_host(f"{BRANCH}-1"))

    def test_another_tickets_branch_is_not_touched(self):
        self.git(self.origin, "branch", f"{BRANCH}0", "trunk")
        self.clean()
        self.assertTrue(self.on_host(f"{BRANCH}0"))

    def test_a_git_folder_that_is_not_an_ordinary_one(self):
        (self.clone / ".git").rename(self.root / "moved")
        (self.clone / ".git").write_text(f"gitdir: {self.root / 'moved'}\n")
        self.assert_kept("isn't an ordinary one")

    def test_something_beside_the_clones_that_is_not_one(self):
        notes = self.root / "worktrees" / KEY / "notes.txt"
        notes.write_text("x")
        self.assertIn("isn't a clone", self.why(self.clean(), str(notes)))
        self.assertTrue(notes.exists())

    def test_a_clone_that_cannot_be_deleted(self):
        real = shutil.rmtree

        def refuse(path, *args, **kwargs):
            if Path(path).parent.name in ("tickets", KEY):
                raise PermissionError
            real(path, *args, **kwargs)

        with mock.patch.object(shutil, "rmtree", refuse):
            result = self.clean()
        self.assertIn("could not be checked (PermissionError)", self.why(result))
        self.assertIn("could not be deleted", self.why(result, str(self.tickets / KEY)))
        self.assertIn(str(self.clone), self.clean(store.read_cleanup(self.state, KEY)).deleted)

    def test_a_host_branch_whose_mr_was_closed(self):
        self.mrs[0]["state"] = "closed"
        self.save_mrs()
        result = self.clean()
        self.assertIn("closed without a merge", self.why(result, f"branch {BRANCH} in portal"))
        self.assertTrue(self.on_host())

    def test_a_host_branch_that_an_open_mr_merges_into(self):
        self.mr("0" * 40, state="open", base=BRANCH, branch=f"{BRANCH}-1")
        self.git(self.origin, "branch", f"{BRANCH}-1", "trunk")
        self.assertIn("an open MR merges into it", self.why(self.clean(), f"branch {BRANCH} in portal"))
        self.assertTrue(self.on_host())

    def test_a_host_that_refuses_to_delete(self):
        hook = self.origin / ".git" / "hooks" / "pre-receive"
        hook.write_text("#!/bin/sh\nexit 1\n")
        hook.chmod(0o755)
        self.assertIn("refused", self.why(self.clean(), f"branch {BRANCH} in portal"))
        self.assertTrue(self.on_host())

    def test_a_branch_in_repos_that_is_checked_out(self):
        self.git(self.source, "fetch", "-q", "origin")
        self.git(self.source, "checkout", "-q", BRANCH)
        self.assertIn("checked out", self.why(self.clean(), f"branch {BRANCH} in {self.source}"))

    def test_a_branch_in_repos_with_a_commit_of_its_own(self):
        self.git(self.source, "fetch", "-q", "origin")
        self.git(self.source, "checkout", "-q", BRANCH)
        sha = self.work("mine", repo=self.source, push=False)
        self.git(self.source, "checkout", "-q", "trunk")
        self.assertIn("on no merged MR", self.why(self.clean(), f"branch {BRANCH} in {self.source}"))
        self.assertEqual(self.git(self.source, "rev-parse", BRANCH), sha)

    def test_a_clone_of_a_repo_that_cannot_be_checked(self):
        shutil.rmtree(self.source)
        self.assert_kept("could not be checked")


class StackTest(CleanUpCase):
    """The second part of a stack merged into the first, ai/portal-7-1, rather than into trunk."""

    PARENT = f"{BRANCH}-1"

    def setUp(self):
        super().setUp()
        self.first = self.work("first", branch=self.PARENT)
        self.second = self.work("second")

    def into_parent(self):
        self.mr(self.second, base=self.PARENT, merge_sha=self.merge("squash", into=self.PARENT))

    def land_parent(self):
        head = self.git(self.origin, "rev-parse", self.PARENT)
        self.mr(head, branch=self.PARENT, merge_sha=self.merge("squash", self.PARENT))

    def test_it_counts_once_the_parents_own_mr_merged(self):
        self.into_parent()
        self.land_parent()
        self.assertEqual(self.clean().kept, [])

    def test_it_counts_once_the_parent_reached_trunk_directly(self):
        self.into_parent()
        self.merge("merge", self.PARENT)
        result = self.clean()
        self.assertEqual(self.why(result), "")
        self.assertFalse(self.clone.exists() or self.on_host())
        self.assertEqual(self.why(result, f"branch {self.PARENT} in portal"), "it never had an MR")

    def test_it_is_kept_while_the_parent_has_not_reached_trunk(self):
        self.into_parent()
        result = self.assert_kept(f"merged into {self.PARENT}")
        self.assertTrue(self.on_host() and self.on_host(self.PARENT))
        self.assertIn(f"merged into {self.PARENT}", self.why(result, f"branch {BRANCH} in portal"))

    def test_it_is_kept_when_the_parent_landed_before_it_merged_in(self):
        self.land_parent()
        self.into_parent()
        self.assert_kept(f"merged into {self.PARENT}")

    def test_it_is_kept_when_it_cannot_be_told(self):
        self.merge("squash", into=self.PARENT)
        self.mr(self.second, base=self.PARENT)
        self.land_parent()
        self.assert_kept(f"merged into {self.PARENT}")


class SubmoduleTest(CleanUpCase):
    def setUp(self):
        super().setUp()
        self.library = self.root / "library"
        self.library.mkdir()
        self.git(self.library, "init", "-q", "-b", "trunk")
        (self.library / "f").write_text("x")
        self.git(self.library, "add", ".")
        self.git(self.library, "commit", "-qm", "library")
        self.git(self.clone, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(self.library), "lib")
        self.git(self.clone, "commit", "-qm", "add the library")
        self.git(self.clone, "push", "-q", "origin", f"HEAD:refs/heads/{BRANCH}")
        sha = self.git(self.clone, "rev-parse", "HEAD")
        self.mr(sha, merge_sha=self.merge("merge"))
        self.inner = Path(self.clone / "lib")

    def test_a_clean_submodule_does_not_keep_the_clone(self):
        self.assertEqual(self.clean().kept, [])

    def test_a_submodule_that_is_no_longer_checked_out_does(self):
        self.git(self.clone, "submodule", "deinit", "-q", "-f", "lib")
        self.assert_kept("isn't checked out")

    def test_a_submodules_own_commit_does(self):
        self.git(self.inner, "-c", "user.name=a", "-c", "user.email=a@b", "commit", "-qm", "mine", "--allow-empty")
        self.git(self.clone, "add", "lib")
        self.git(self.clone, "commit", "-qm", "move the library")
        self.git(self.clone, "push", "-q", "origin", f"HEAD:refs/heads/{BRANCH}")
        self.mr(self.git(self.clone, "rev-parse", "HEAD"), merge_sha=self.merge("merge"))
        self.assert_kept("in its submodule lib")
