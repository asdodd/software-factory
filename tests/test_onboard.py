import json
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

from factory import learning, new_ticket, onboard
from factory.board_tab import Source
from factory.config import load_config
from factory.lessons import kit_name
from factory.mirror import git
from factory.tab_start import TAB
from factory.store import write_up_next
from factory.tracker import FileTracker, Scope, named_repos

WHO = ("-c", "user.name=A", "-c", "user.email=a@example.com", "-c", "commit.gpgsign=false")
FULL = [".software-factory/PROFILE.md", "AGENTS.md", "tests/test_a.py", ".github/workflows/ci.yml"]


def commit(clone: Path, *names: str) -> None:
    for name in names:
        (clone / name).parent.mkdir(parents=True, exist_ok=True)
        (clone / name).write_text("x\n")
    git("-C", clone, "add", "-A").check_returncode()
    git("-C", clone, *WHO, "commit", "-q", "--allow-empty", "-m", "Work").check_returncode()


def lacking(repo: onboard.Repo) -> list[str]:
    return [part.name for part in repo.missing or ()]


class JudgeTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.kit = Path(folder.name)

    def judge(self, files, branch_only=False):
        return onboard.judge("portal", files, branch_only, self.kit)

    def keep_in_kit(self):
        (self.kit / "repo_profiles/portal").mkdir(parents=True)
        (self.kit / "repo_profiles/portal/PROFILE.md").write_text("x")

    def test_what_a_repo_lacks(self):
        self.assertEqual(lacking(self.judge(["main.py"])), ["Profile", "Agent instructions", "Tests", "CI"])
        self.assertEqual(lacking(self.judge(FULL)), [])
        self.assertEqual(lacking(self.judge(["docs/AGENTS.md", *FULL[2:]])), ["Profile", "Agent instructions"])

    def test_it_is_ready_without_tests_but_not_without_what_the_setup_ticket_adds(self):
        self.assertTrue(self.judge(FULL[:2]).ready)
        self.assertFalse(self.judge(FULL[1:]).ready)
        self.assertFalse(self.judge(None).ready)

    def test_a_profile_in_the_kit_counts(self):
        self.keep_in_kit()
        self.assertEqual(lacking(self.judge(FULL[1:])), [])

    def test_a_branch_only_repo_needs_only_a_profile_and_only_the_kits(self):
        self.assertEqual(lacking(self.judge(FULL, branch_only=True)), ["Profile"])
        self.keep_in_kit()
        self.assertEqual(lacking(self.judge(FULL[2:], branch_only=True)), [])

    def test_a_branch_only_repos_ticket_puts_the_files_into_the_kit(self):
        for files in (FULL, None):
            with self.subTest(files):
                text = onboard.ticket(self.judge(files, branch_only=True))
                self.assertIn(f"`repo_profiles/portal/PROFILE.md` in `{kit_name()}`", text)
                self.assertIn("Nothing is pushed to `portal`.", text)
                self.assertNotIn(".software-factory/PROFILE.md", text)


class LookTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        host, self.clone, self.other = self.root / "host.git", self.root / "repos/portal", self.root / "other"
        git("init", "-q", "--bare", "-b", "main", host).check_returncode()
        git("clone", "-q", host, self.other).check_returncode()
        git("-C", self.other, "checkout", "-q", "-B", "main").check_returncode()
        commit(self.other, "main.py")
        git("-C", self.other, "push", "-q", "origin", "main").check_returncode()
        git("clone", "-q", host, self.clone).check_returncode()
        self.config = self.root / "factory.toml"
        self.config.write_text(
            '[scope]\nmode = "mine"\nuser = "a"\nprojects = ["SIM"]\nrepos = ["portal", "billing"]\n'
            f'[tickets]\nkind = "file"\npath = "{self.root}/tracker.json"\n'
        )
        self.source = Source(str(self.config), self.root / "state", self.root / "control", self.root / "tickets")

    def look(self):
        cfg = {"scope": {"repos": ["portal", "billing"]}}
        return {repo.name: repo for repo in onboard.look(cfg, self.root)}

    def test_what_was_merged_counts_before_anyone_pulls(self):
        self.assertIsNone(self.look()["billing"].missing)
        self.assertEqual(len(lacking(self.look()["portal"])), 4)
        commit(self.other, *FULL)
        git("-C", self.other, "push", "-q", "origin", "main").check_returncode()
        self.assertTrue(self.look()["portal"].ready)

    def test_without_its_host_the_clone_is_looked_at(self):
        (self.root / "host.git").rename(self.root / "gone.git")
        self.assertEqual(len(lacking(self.look()["portal"])), 4)

    def test_the_command_looks_at_a_tickets_clone(self):
        def run():
            with redirect_stdout(StringIO()) as out:
                return onboard.main(["portal", "--path", str(self.clone)]), out.getvalue()

        code, said = run()
        self.assertEqual(code, 1)
        self.assertIn("missing  Profile", said)
        commit(self.clone, *FULL[:2])
        code, said = run()
        self.assertEqual(code, 0)
        self.assertIn("missing  Tests", said)

    def test_the_setup_ticket_can_be_made_and_is_then_not_offered_again(self):
        page = TAB.views["start-repos"](self.source, 0)
        self.assertEqual(page.count("Make Setup Ticket"), 2)
        repo = self.look()["portal"]
        asked = {"title": onboard.title("portal"), "repo": "portal", "text": onboard.ticket(repo)}
        (self.root / "tracker.json").write_text(json.dumps({"tickets": {}}))
        tracker, scope = FileTracker(self.root / "tracker.json"), Scope(
            "mine", "a", frozenset({"SIM"}), frozenset({"portal"})
        )
        self.assertIn("Up Next", new_ticket.make(asked, tracker, scope, print))

        waiting = {"key": "SIM-1", "title": asked["title"], "url": "", "priority": "", "waits": ""}
        write_up_next(self.source.state, {"at": 0, "auto": False, "tickets": [waiting]})
        page = TAB.views["start-repos"](self.source, 0)
        self.assertEqual(page.count("Make Setup Ticket"), 1)
        self.assertIn("SIM-1 does it", page)

    def test_a_repo_that_is_set_up_can_be_learned_once_at_a_time(self):
        cfg = load_config(str(self.config))
        page = TAB.views["start-repos"]
        self.assertNotIn("Learn This Repo", page(self.source, 0))
        self.assertEqual(learning.choices(cfg, self.root, "portal")["text"], "")
        commit(self.other, *FULL)
        git("-C", self.other, "push", "-q", "origin", "main").check_returncode()
        self.assertEqual(page(self.source, 0).count('data-learn="portal"'), 1)
        found = learning.choices(cfg, self.root, "portal", ["portal", "billing"])
        self.assertEqual(found["picked"], ["portal"])
        self.assertEqual(
            [(one["name"], one["ready"]) for one in found["repos"]], [("portal", True), ("billing", False)]
        )
        write_up_next(
            self.source.state,
            {
                "at": 0,
                "auto": False,
                "tickets": [{"key": "SIM-2", "title": found["title"], "url": "", "priority": "", "waits": ""}],
            },
        )
        self.assertIn("SIM-2 learns it", page(self.source, 0))
        self.assertNotIn("data-learn", page(self.source, 0))

    def test_a_repo_that_was_learned_is_refreshed_from_there(self):
        commit(self.other, *FULL, ".software-factory/LEARNED.md")
        git("-C", self.other, "push", "-q", "origin", "main").check_returncode()
        self.assertTrue(self.look()["portal"].learned)
        page = TAB.views["start-repos"](self.source, 0)
        self.assertIn("Refresh What Was Learned", page)
        self.assertNotIn("Learn This Repo", page)
        found = learning.choices(load_config(str(self.config)), self.root, "portal")
        self.assertTrue(found["again"])
        self.assertIn("## Learned before: `portal`", found["text"])
        self.assertEqual(learning.learned_by([(found["title"], "SIM-5")]), {"portal": "SIM-5"})

    def test_a_branch_only_repo_was_learned_when_the_kit_says_so(self):
        kit = self.root / "kit"
        (kit / "repo_profiles/portal").mkdir(parents=True)
        for name in ("PROFILE.md", "LEARNED.md"):
            files = [*FULL, ".software-factory/LEARNED.md"]
            self.assertFalse(onboard.judge("portal", files, True, kit).learned)
            (kit / "repo_profiles/portal" / name).write_text("x")
        self.assertTrue(onboard.judge("portal", FULL, True, kit).learned)

    def test_a_learning_ticket_names_every_repo_the_way_the_factory_reads_it(self):
        text = learning.ticket(["portal", "billing"], ["billing"])
        self.assertEqual(
            named_repos(f"{text}\n\nRepo: portal", {"portal": "a/portal", "billing": "a/billing"}),
            ("portal", "billing"),
        )
        self.assertTrue((onboard.KIT / learning.SKILL).is_file())
        self.assertIn("Nothing is written in `billing`", text)
        keys = learning.learned_by([(learning.title(["portal", "billing"]), "SIM-3"), ("Fix portal", "SIM-4")])
        self.assertEqual(keys, {"portal": "SIM-3", "billing": "SIM-3"})
        self.assertLessEqual(len(learning.title([f"a-long-repo-name-{n}" for n in range(20)])), 120)

    def test_the_guide_is_new_until_a_ticket_is_claimed(self):
        self.assertIn('data-new="yes"', TAB.view(self.source, 0))
        (self.source.state / "sessions").mkdir(parents=True)
        (self.source.state / "sessions/SIM-1.json").write_text("{}")
        self.assertIn('data-new="no"', TAB.view(self.source, 0))


if __name__ == "__main__":
    unittest.main()
