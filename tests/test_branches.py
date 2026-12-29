"""A repo with one branch that gets work, and one with two, from the ticket to its MRs."""

import json
import os
import sys
import unittest
from unittest import mock

from factory import cleanup, knob_checks, knobs, mirror, onboard, services, tab_settings, workspaces
from factory.agent import Runner
from factory.board_tab import Source
from factory.config import load_config
from factory.hook import FACTORY_RUN
from factory.store import Finished, read_record
from factory.supervisor import load
from factory.tracker import named_branches
from tests.test_workspaces import RepoCase

AGENT = (
    "import json, pathlib, sys;"
    "root = pathlib.Path(sys.argv[1]);"
    "(root / 'prompt').write_text(sys.argv[-1]);"
    "folder = root / 'tickets' / 'SIM-1'; folder.mkdir(parents=True, exist_ok=True);"
    "(folder / 'STATE.md').write_text('Stage: publish (pass)\\nNext: review\\nWaiting on: nothing\\n' "
    "+ (root / 'more').read_text());"
    "print(json.dumps({'session_id': 'S'}))"
)


class NamedBranchesTest(unittest.TestCase):
    def test_the_line_a_person_writes(self):
        for text, named in (
            ("Branches: main, release/2.x", ("main", "release/2.x")),
            ("Branch: `release/2.x`", ("release/2.x",)),
            ("**Branches:** main and release/2.x.", ("main", "release/2.x")),
            ("- target branch: next", ("next",)),
            ("The branch is main.", ()),
        ):
            with self.subTest(text):
                self.assertEqual(named_branches(text), named)

    def test_the_usual_one_is_taken_without_a_name(self):
        listed = {"portal": ["main", "release/2.x"], "billing": "develop"}
        self.assertEqual(services.picked(listed), {"portal": ["main"], "billing": ["develop"]})
        self.assertEqual(services.picked(listed, ["release/2.x", "typo"])["portal"], ["release/2.x"])
        self.assertEqual(services.picked(listed, ["release/2.x", "main"])["portal"], ["main", "release/2.x"])

    def test_the_setting_is_text_or_a_list(self):
        cfg = {"code": {"targets": {"portal": ["main", "release/2.x"], "billing": "develop"}}}
        self.assertEqual(services.targets(cfg), {"portal": "main", "billing": "develop"})
        for wrong in ([], "", [1]):
            with self.assertRaises(TypeError):
                services.target_lists({"code": {"targets": {"portal": wrong}}})

    def test_a_ticket_with_no_line_is_asked_about_only_where_there_is_a_choice(self):
        said = services.targets_note({"portal": ["main", "release/2.x"]}, key="A-1", triage=True)
        self.assertIn("ask only if you can't", said)
        self.assertNotIn("ask only", services.targets_note({"portal": "main"}, key="A-1", triage=True))
        self.assertNotIn("ask only", services.targets_note({"portal": ["main", "release/2.x"]}, key="A-1"))


class FromTicketToMRTest(RepoCase):
    def setUp(self):
        super().setUp()
        self.git(self.origin, "checkout", "-q", "-b", "release/2.x")
        self.commit("release-only", "old\n")
        self.git(self.origin, "checkout", "-q", "trunk")
        self.git(self.root, "clone", "-q", str(self.origin), str(self.root / "repos" / "portal"))
        self.tracker = self.root / "tracker.json"
        self.config = self.root / "factory.toml"

    def settings(self, targets):
        self.config.write_text(
            f'[supervisor]\nstate_dir = "{self.root}/state"\ncontrol_dir = "{self.root}/control"\n'
            '[scope]\nmode = "mine"\nuser = "a"\nprojects = ["SIM"]\nrepos = ["portal"]\n'
            f'[tickets]\nkind = "file"\npath = "{self.tracker}"\n[code.projects]\nportal = "org/portal"\n'
            f"[code.targets]\nportal = {json.dumps(targets)}\n"
            f'[launcher]\nstart = ["true"]\nstop = ["true"]\n[agent]\ntickets_dir = "{self.root}/tickets"\n'
        )

    def ticket(self, text, **more):
        ticket = {"repos": ["portal"], "assignee": "a", "labels": ["ai-ready"], "title": "Fix", "text": text}
        self.tracker.write_text(
            json.dumps({"tickets": {"SIM-1": ticket | more}, "repo_branches": {"portal": ["trunk", "release/2.x"]}})
        )

    def run_agent(self, more=""):
        (self.root / "more").write_text(more)
        command = [sys.executable, "-c", AGENT, str(self.root), "{prompt}"]
        runner = Runner(
            "SIM-1",
            self.root / "state",
            max_agents=1,
            agent={"first": command, "resume": command, "tickets_dir": str(self.root / "tickets")},
            max_failures=1,
            workspace=self.root,
            targets=lambda: services.target_lists(load_config(str(self.config))),
            projects=lambda: {"portal": "org/portal"},
        )
        self.assertTrue(runner.once())
        return (self.root / "prompt").read_text()

    def publish(self, clone, branch, base):
        self.git(clone, "checkout", "-q", "-B", branch, f"origin/{base}")
        (clone / "change").write_text(f"{base}\n")
        self.git(clone, "add", "change")
        self.git(clone, "commit", "-qm", f"For {base}")
        self.git(clone, "push", "-q", "origin", branch)
        return self.git(clone, "rev-parse", "HEAD")

    def merge(self, branches):
        """A person merges an MR for each, and closes the ticket."""
        mrs = []
        for number, (branch, base, sha) in enumerate(branches, 1):
            self.git(self.origin, "checkout", "-q", base)
            self.git(self.origin, "merge", "-q", "--no-ff", "-m", f"Merge {branch}", branch)
            mrs.append({
                "repo": "portal",
                "number": number,
                "sha": sha,
                "state": "merged",
                "conflict": False,
                "url": "",
                "branch": branch,
                "base": base,
            })
        self.git(self.origin, "checkout", "-q", "trunk")
        data = json.loads(self.tracker.read_text())
        data["tickets"]["SIM-1"].update(mrs=mrs, closed=True, merged=True)
        self.tracker.write_text(json.dumps(data))

    def test_two_branches(self):
        self.settings(["trunk", "release/2.x"])
        self.ticket("Fix it.\n\nBranches: trunk, release/2.x")
        supervisor = load(str(self.config))
        supervisor.claim("SIM-1")
        self.assertEqual(read_record(self.root / "state", "SIM-1")["branches"], ["trunk", "release/2.x"])
        prompt = self.run_agent()
        self.assertIn("Open one MR into each: ai/SIM-1 into trunk, ai/SIM-1-1 into release/2.x", prompt)
        clone = self.root / "worktrees" / "SIM-1" / "portal"
        self.assertEqual(self.git(clone, "rev-parse", "--abbrev-ref", "origin/HEAD"), "origin/trunk")
        first = self.publish(clone, "ai/SIM-1", "trunk")
        second = self.publish(clone, "ai/SIM-1-1", "release/2.x")

        note = workspaces.review_note(
            self.root, "SIM-1", services.target_lists(load_config(str(self.config))), ["trunk", "release/2.x"]
        )
        self.assertIn("diff origin/trunk...HEAD", note)
        self.assertIn("diff origin/release/2.x...origin/ai/SIM-1-1", note)

        ticket = supervisor.tracker.get("SIM-1")
        self.git(self.origin, "checkout", "-q", "release/2.x")
        self.commit("change", "theirs\n")
        self.git(self.origin, "checkout", "-q", "trunk")
        for branch, base, conflicts in (("ai/SIM-1", "trunk", False), ("ai/SIM-1-1", "release/2.x", True)):
            listed = services.target_lists(load_config(str(self.config)))
            into = services.target_of(listed, ["trunk", "release/2.x"], "portal", ticket.key, branch)
            self.assertEqual(into, base)
            self.assertEqual(mirror.conflict(self.root / "mirror", clone, branch, into), conflicts)
        self.git(self.origin, "checkout", "-q", "release/2.x")
        self.git(self.origin, "reset", "-q", "--hard", "HEAD~1")

        self.merge([("ai/SIM-1", "trunk", first), ("ai/SIM-1-1", "release/2.x", second)])
        result = supervisor.tracker.mrs_from("portal", "ai/SIM-1-1")
        self.assertEqual([mr.base for mr in result], ["release/2.x"])
        self.clean_up(clone)

    def test_one_branch(self):
        self.settings("release/2.x")
        self.ticket("Fix it.")
        supervisor = load(str(self.config))
        supervisor.claim("SIM-1")
        self.assertNotIn("branches", read_record(self.root / "state", "SIM-1"))
        prompt = self.run_agent()
        self.assertIn("The target branch of portal is release/2.x", prompt)
        self.assertNotIn("ai/SIM-1-1", prompt)
        clone = self.root / "worktrees" / "SIM-1" / "portal"
        self.assertTrue((clone / "release-only").exists())
        sha = self.publish(clone, "ai/SIM-1", "release/2.x")
        self.merge([("ai/SIM-1", "release/2.x", sha)])
        self.clean_up(clone)

    def clean_up(self, clone):
        cfg = load_config(str(self.config))
        task = Finished(key="SIM-1", repos=["portal"], mrs={}, reason="merged")
        tracker = services.make_tracker(cfg, "a")
        result = cleanup.clean_up(self.root / "tickets", self.root / "state", task, tracker, services.targets(cfg))
        self.assertEqual(result.kept, [])
        self.assertFalse(clone.exists())

    def test_what_triage_writes_is_kept(self):
        self.settings(["trunk", "release/2.x"])
        self.ticket("Customers on the old release see it.")
        load(str(self.config)).claim("SIM-1")
        self.assertIn("has no `Branches:` line", self.run_agent("Branches: release/2.x\n"))
        self.assertEqual(read_record(self.root / "state", "SIM-1")["branches"], ["release/2.x"])


class SetUpTest(RepoCase):
    def setUp(self):
        super().setUp()
        person = mock.patch.dict(os.environ)
        person.start()
        self.addCleanup(person.stop)
        os.environ.pop(FACTORY_RUN, None)
        self.git(self.origin, "checkout", "-q", "-b", "release/2.x")
        self.commit("AGENTS.md", "About.\n")
        self.git(self.origin, "checkout", "-q", "trunk")
        self.git(self.root, "clone", "-q", str(self.origin), str(self.root / "repos" / "portal"))
        self.config = self.root / "factory.toml"
        self.config.write_text(
            '[scope]\nmode = "mine"\nuser = "a"\nprojects = ["SIM"]\nrepos = ["portal"]\n'
            f'[tickets]\nkind = "file"\npath = "{self.root}/tracker.json"\n'
        )
        (self.root / "tracker.json").write_text(
            json.dumps({"tickets": {}, "repo_branches": {"portal": ["trunk", "release/2.x"]}})
        )

    def choose(self, picked=None):
        return onboard.choices(load_config(str(self.config)), self.root, "portal", picked)

    def missing(self, found, name):
        [one] = [one for one in found["branches"] if one["name"] == name]
        return [part["name"] for part in one.get("parts", []) if part["missing"]]

    def test_the_default_branch_is_picked_and_each_picked_one_is_looked_at(self):
        found = self.choose()
        self.assertEqual((found["picked"], len(found["branches"])), (["trunk"], 2))
        self.assertNotIn("parts", found["branches"][1])
        found = self.choose(["trunk", "release/2.x"])
        self.assertIn("Agent instructions", self.missing(found, "trunk"))
        self.assertNotIn("Agent instructions", self.missing(found, "release/2.x"))
        self.assertIn("On `release/2.x`:", found["text"])
        self.assertIn("Open one MR into each of these branches", found["text"])
        self.assertEqual(named_branches(found["text"]), ("trunk", "release/2.x"))

    def test_the_picked_branches_are_kept_after_the_usual_one(self):
        onboard.keep_branches(str(self.config), "portal", ["trunk"])
        self.assertNotIn("targets", self.config.read_text())
        onboard.keep_branches(str(self.config), "portal", ["release/2.x"])
        self.assertEqual(services.target_lists(load_config(str(self.config))), {"portal": ["trunk", "release/2.x"]})
        with self.assertRaisesRegex(SystemExit, "no branch typo"):
            onboard.keep_branches(str(self.config), "portal", ["typo"])

    def test_settings_shows_and_changes_them(self):
        source = Source(str(self.config), self.root / "state", self.root / "control", self.root / "tickets")
        self.assertIn(">portal:</textarea>", tab_settings.view(source, 0))
        said = knobs.command(str(self.config), json.dumps({"code.targets": "portal: trunk, release/2.x"}))
        self.assertIn("is now portal: trunk, release/2.x", said)
        self.assertIn(">portal: trunk, release/2.x</textarea>", tab_settings.view(source, 0))
        knobs.command(str(self.config), json.dumps({"code.targets": "portal:"}))
        self.assertEqual(services.target_lists(load_config(str(self.config))), {})
        with self.assertRaisesRegex(SystemExit, "can't name payroll"):
            knobs.command(str(self.config), json.dumps({"code.targets": "payroll: trunk"}))

    def test_a_branch_that_is_not_there_is_refused(self):
        cfg = load_config(str(self.config))
        found = knob_checks.look(cfg, {"code.targets": "portal: trunk, typo"}, git=False)
        self.assertEqual(found["code.targets"], {"state": "bad", "why": "portal has no branch typo."})


if __name__ == "__main__":
    unittest.main()
