import contextlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from factory import tab_teach, teaching
from factory.board_tab import Source
from factory.recurring_run import Recurring
from factory.supervisor import main as supervisor

REPOS = ("portal", "billing")


def page(title="How sign-in works", body="It checks a password.", repos="portal, billing", topic="Security"):
    return f"---\ntitle: {title}\nrepos: {repos}\ntopic: {topic}\n---\n\n{body}"


class Launcher:
    def __init__(self):
        self.calls = []

    def start(self, key):
        self.calls.append(("start", key))

    def stop(self, key):
        self.calls.append(("stop", key))


class TeachingTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.state = self.root / "state"
        self.state.mkdir()

    def do(self, what, now=100.0, **more):
        return teaching.command(self.state, {"do": what, **more}, now)

    def answer(self, said, now=200.0):
        job = teaching.next_up(self.state)
        teaching.finish(self.state, job, said, REPOS, now)
        return teaching.read(self.state, job.note["id"])

    def lesson(self, **given):
        self.do("ask", question="How does sign-in work?")
        return self.answer(page(**given))["id"]

    def test_the_page_is_a_file_headed_by_its_title_repos_and_topic(self):
        id = self.lesson(repos="portal, elsewhere, portal", topic="security")
        self.assertEqual(
            teaching.page_path(self.state, id).read_text(),
            page(repos="portal") + "\n",
        )

    def test_an_answer_without_those_lines_is_still_kept_under_the_question(self):
        self.do("ask", question="How does sign-in work?")
        id = self.answer("It checks a password.")["id"]
        found = teaching.page_of(self.state, id)
        self.assertEqual((found.title, found.repos, found.topic), ("How does sign-in work?", (), "Other"))

    def test_questions_asked_at_once_are_separate_and_answered_in_turn(self):
        self.do("ask", question="One?")
        self.do("ask", question="Two?")
        newest, oldest = teaching.every(self.state)
        self.assertNotEqual(newest["id"], oldest["id"])
        self.assertEqual(teaching.next_up(self.state).note["id"], oldest["id"])

    def test_a_follow_up_rewrites_a_page_that_is_not_saved(self):
        id = self.lesson()
        self.do("follow", id=id, question="And sign-out?")
        note = self.answer(f"It ends the session.\n=== PAGE ===\n{page(body='Both ways.')}")
        self.assertEqual(teaching.page_of(self.state, id).body, "Both ways.")
        self.assertEqual((note["turns"][0]["answer"], note["turns"][0]["changed"]), ("It ends the session.", True))

    def test_a_saved_page_changes_only_by_add_to_page(self):
        id = self.lesson()
        self.do("follow", id=id, question="And sign-out?")
        self.do("save", id=id)
        note = self.answer(f"It ends the session.\n=== PAGE ===\n{page(body='Rewritten.')}")
        self.assertEqual(teaching.page_of(self.state, id).body, "It checks a password.")
        self.assertNotIn("changed", note["turns"][0])
        self.do("add", id=id, turn=0)
        note = self.answer(page(body="Both ways."))
        self.assertEqual(teaching.page_of(self.state, id).body, "Both ways.")
        self.assertEqual((note["turns"][0]["add"], "saved" in note), (teaching.DONE, True))

    def test_an_add_that_is_not_a_page_leaves_the_page_and_can_be_tried_again(self):
        id = self.lesson()
        self.do("save", id=id)
        self.do("follow", id=id, question="And sign-out?")
        self.answer("It ends the session.")
        self.do("add", id=id, turn=0)
        self.assertEqual(self.answer("I could not.")["turns"][0]["add"], teaching.FAILED)
        self.assertEqual(teaching.page_of(self.state, id).body, "It checks a password.")
        self.do("add", id=id, turn=0)
        self.assertEqual(teaching.next_up(self.state).kind, teaching.ADD)

    def test_what_cannot_be_done_is_refused(self):
        self.do("ask", question="One?")
        pending = teaching.every(self.state)[0]["id"]
        for what, given in (
            ("ask", {"question": "  "}),
            ("follow", {"id": pending, "question": "More?"}),
            ("save", {"id": pending}),
            ("delete", {"id": "../../recurring"}),
        ):
            with self.subTest(what=what, **given), self.assertRaises(SystemExit):
                self.do(what, **given)
        self.answer(page())
        self.do("follow", id=pending, question="More?")
        for what, given in (("follow", {"question": "Again?"}), ("add", {"turn": 0}), ("add", {"turn": -1})):
            with self.subTest(what=what, **given), self.assertRaises(SystemExit):
                self.do(what, id=pending, **given)

    def test_deleting_takes_both_files_and_a_late_answer_is_dropped(self):
        id = self.lesson()
        self.do("follow", id=id, question="More?")
        job = teaching.next_up(self.state)
        self.do("delete", id=id)
        teaching.finish(self.state, job, "Late.", REPOS)
        self.assertEqual(list(teaching.page_path(self.state, id).parent.glob("NOTE-*")), [])

    def test_a_run_starts_while_a_question_waits_and_not_when_halted(self):
        launcher = Launcher()
        teaching.tend(self.state, False, launcher)
        self.do("ask", question="One?")
        teaching.tend(self.state, True, launcher)
        teaching.tend(self.state, False, launcher)
        self.answer(page())
        teaching.tend(self.state, False, launcher)
        self.assertEqual(launcher.calls, [("start", teaching.KEY)])

    def run_agent(self, program):
        """One real run, with a script in the agent's place and folders in the clones'."""
        for name in REPOS:
            (self.root / "repos" / name / ".git").mkdir(parents=True, exist_ok=True)
        cfg = {
            "supervisor": {
                "state_dir": str(self.state),
                "control_dir": str(self.root / "control"),
                "max_agents": 1,
                "max_per_model": {},
            },
            "scope": {"repos": list(REPOS)},
            "agent": {"suggest": [sys.executable, "-c", program, str(self.root), "{prompt}"], "model_args": []},
        }
        run = Recurring(teaching.TASK, cfg, self.root, str(self.root / "factory.toml"))

        def clone(run, folder, repos):
            return {name: self.root / "worktrees" / folder / name for name in repos}

        with mock.patch.object(Recurring, "_clone", clone):
            self.assertTrue(run.step())
        return teaching.every(self.state)[0]

    def test_the_agent_is_given_every_repo_and_for_a_follow_up_the_lesson_so_far(self):
        says = "import json, sys, pathlib; {}; print(json.dumps({{'result': said}}))"
        self.do("ask", question="How does sign-in work?")
        note = self.run_agent(says.format(f"said = {page(body='')!r} + sys.argv[2]"))
        told = teaching.page_of(self.state, note["id"]).body
        for said in (teaching.SKILL, "- portal: worktrees/recur-teach/portal", "- billing: ", "How does sign-in work?"):
            self.assertIn(said, told)
        self.do("follow", id=note["id"], question="And sign-out?")
        note = self.run_agent(
            says.format("said = (pathlib.Path(sys.argv[1]) / 'worktrees/recur-teach/lesson.md').read_text()")
        )
        self.assertIn("title: How sign-in works", note["turns"][0]["answer"])

    def test_a_run_that_fails_says_so_and_is_not_tried_again(self):
        self.do("ask", question="One?")
        note = self.run_agent("raise SystemExit(1)")
        self.assertIn("didn't work", note["error"])
        self.assertIsNone(teaching.next_up(self.state))

    def test_the_views_escape_what_was_typed_and_answered(self):
        self.do("ask", question='<img src=x onerror=alert(1)> "quoted"')
        id = self.answer(page(title="<b>Title</b>", body='<script>alert(1)</script> "x"'))["id"]
        source = Source("", self.state, self.root / "control", self.root / "tickets", id)
        for shown in (tab_teach.note(source, 0), tab_teach.view(source, 0)):
            self.assertNotIn("<img", shown)
            self.assertNotIn("<script", shown)
            self.assertNotIn("<b>Title", shown)

    def test_an_example_is_shown_only_while_there_is_no_lesson(self):
        source = Source("", self.state, self.root / "control", self.root / "tickets", "NOTE-0")
        self.assertIn("This is an example", tab_teach.view(source, 0))
        shown = tab_teach.note(source, 0)
        self.assertIn("This is an example", shown)
        for acts in ("data-save", "data-forget", "data-add"):
            self.assertNotIn(acts, shown)
        self.do("ask", question="One?")
        self.assertNotIn("example", tab_teach.view(source, 0))

    def test_the_command_line_takes_a_question(self):
        config = self.root / "factory.toml"
        config.write_text(
            f'[supervisor]\nstate_dir = "{self.state}"\ncontrol_dir = "{self.root / "control"}"\n'
            '[scope]\nuser = "me"\nrepos = ["portal"]\n'
            f'[tickets]\nkind = "file"\npath = "{self.root / "tickets.json"}"\n'
            '[launcher]\nstart = ["true"]\nstop = ["true"]\n'
        )
        asked = json.dumps({"do": "ask", "question": "How?"})
        with mock.patch("sys.stdout"), contextlib.suppress(SystemExit):
            supervisor(["--config", str(config), "teach", asked])
        self.assertEqual([one["question"] for one in teaching.every(self.state)], ["How?"])


if __name__ == "__main__":
    unittest.main()
