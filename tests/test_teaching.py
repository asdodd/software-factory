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

REPOS = ("portal",)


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

    def ask(self, question="How does sign-in work?", now=100.0):
        teaching.command(self.state, {"do": "ask", "repo": "portal", "question": question}, REPOS, now)
        return teaching.every(self.state)[0]

    def test_a_question_is_kept_until_it_is_deleted(self):
        first, second = self.ask(), self.ask("And sign-out?", now=100.0)
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual(teaching.next_up(self.state)["id"], first["id"])
        teaching.answer(self.state, first["id"], "# Sign-in\n\nIt checks a password.", now=200)
        self.assertEqual(
            (teaching.read(self.state, first["id"])["title"], teaching.read(self.state, first["id"])["answer"]),
            ("Sign-in", "It checks a password."),
        )
        self.assertEqual(teaching.next_up(self.state)["id"], second["id"])
        teaching.command(self.state, {"do": "delete", "id": first["id"]}, REPOS)
        self.assertEqual([one["id"] for one in teaching.every(self.state)], [second["id"]])

    def test_only_a_known_repo_a_question_and_a_note_that_is_there_are_taken(self):
        for asked in (
            {"do": "ask", "repo": "../other", "question": "What?"},
            {"do": "ask", "repo": "portal", "question": "  "},
            {"do": "delete", "id": "../../recurring"},
            {"do": "delete", "id": "NOTE-1"},
        ):
            with self.subTest(asked=asked), self.assertRaises(SystemExit):
                teaching.command(self.state, asked, REPOS)
        self.assertEqual(teaching.every(self.state), [])

    def test_the_title_is_the_lessons_first_heading_or_the_question(self):
        self.assertEqual(
            teaching.parse("Here it is.\n\n# How `sign_in` works\n\nBody", "q"), ("How sign_in works", "Body")
        )
        self.assertEqual(teaching.parse("```sh\n# a comment\n```", "How?")[0], "How?")
        self.assertEqual(len(teaching.parse("No heading", "word " * 50)[0]), teaching.TITLE_CHARS)

    def test_an_answer_for_a_deleted_note_is_dropped(self):
        note = self.ask()
        teaching.command(self.state, {"do": "delete", "id": note["id"]}, REPOS)
        teaching.answer(self.state, note["id"], "# Late")
        self.assertEqual(teaching.every(self.state), [])

    def test_a_run_starts_while_a_question_waits_and_stops_when_halted(self):
        launcher = Launcher()
        teaching.tend(self.state, False, launcher)
        note = self.ask()
        teaching.tend(self.state, True, launcher)
        teaching.tend(self.state, False, launcher)
        teaching.answer(self.state, note["id"], "# Done")
        teaching.tend(self.state, False, launcher)
        self.assertEqual(launcher.calls, [("start", teaching.KEY)])

    def run_agent(self, program):
        """One real run, with a script in the agent's place and a folder in the clone's."""
        clone = self.root / "worktrees" / "recur-teach" / "portal"
        cfg = {
            "supervisor": {
                "state_dir": str(self.state),
                "control_dir": str(self.root / "control"),
                "max_agents": 1,
                "max_per_model": {},
            },
            "agent": {"suggest": [sys.executable, "-c", program, "{prompt}"], "model_args": []},
        }
        run = Recurring(teaching.TASK, cfg, self.root, str(self.root / "factory.toml"))
        with mock.patch.object(Recurring, "_clone", lambda self, folder, repos: {"portal": clone}):
            self.assertTrue(run.step())
        return teaching.every(self.state)[0]

    def test_the_agent_is_told_the_skill_the_clone_and_the_question_and_its_lesson_is_kept(self):
        self.ask()
        note = self.run_agent("import json, sys; print(json.dumps({'result': '# Signing in\\n\\n' + sys.argv[1]}))")
        self.assertEqual((note["title"], note.get("failed")), ("Signing in", None))
        for said in (teaching.SKILL, "worktrees/recur-teach/portal", "How does sign-in work?"):
            self.assertIn(said, note["answer"])

    def test_a_run_that_fails_says_so_and_is_not_tried_again(self):
        self.ask()
        note = self.run_agent("raise SystemExit(1)")
        self.assertTrue(note["failed"])
        self.assertIn("didn't work", note["answer"])
        self.assertIsNone(teaching.next_up(self.state))

    def test_the_page_escapes_what_was_typed_and_answered(self):
        note = self.ask('<img src=x onerror=alert(1)> "quoted"')
        teaching.answer(self.state, note["id"], '# <b>Title</b>\n\n<script>alert(1)</script> "x"')
        source = Source("", self.state, self.root / "control", self.root / "tickets", note["id"])
        shown = tab_teach.note(source, 0)
        self.assertNotIn("<img", shown)
        self.assertNotIn("<script", shown)
        self.assertNotIn("<b>Title", shown)

    def test_the_command_line_asks_for_a_repo_in_scope(self):
        config = self.root / "factory.toml"
        config.write_text(
            f'[supervisor]\nstate_dir = "{self.state}"\ncontrol_dir = "{self.root / "control"}"\n'
            '[scope]\nuser = "me"\nrepos = ["portal"]\n'
            f'[tickets]\nkind = "file"\npath = "{self.root / "tickets.json"}"\n'
            '[launcher]\nstart = ["true"]\nstop = ["true"]\n'
        )
        asked = json.dumps({"do": "ask", "repo": "portal", "question": "How?"})
        with mock.patch("sys.stdout"), contextlib.suppress(SystemExit):
            supervisor(["--config", str(config), "teach", asked])
        self.assertEqual([one["question"] for one in teaching.every(self.state)], ["How?"])


if __name__ == "__main__":
    unittest.main()
