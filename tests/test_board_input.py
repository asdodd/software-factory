"""The board's text entry, through a real terminal, real HTTP requests and the real supervisor."""

import http.client
import json
import os
import pty
import subprocess
import sys
import threading
import time
import unittest
from urllib.parse import urlencode, urlsplit

from factory import inbox, recurring
from factory.board_input import GLOBAL_HELP, HELP, TICKET_HELP, LineEditor, make_server, parse, parse_for, run
from factory.driver import person_drives
from factory.tracker import READY
from tests.test_conversations import ConversationCase
from tests.test_simulation import KIT, ME


class ParseTest(unittest.TestCase):
    def test_a_line_becomes_one_supervisor_command(self):
        for line, command in (
            ("PROJ-1 go ahead", ["prompt", "--", "PROJ-1", "go ahead"]),
            ("PROJ-1 --help; rm -rf /", ["prompt", "--", "PROJ-1", "--help; rm -rf /"]),
            ("halt", ["halt"]),
            ("halt PROJ-1", ["halt", "--ticket", "PROJ-1"]),
            ("resume PROJ-1", ["resume", "--ticket", "PROJ-1"]),
            ("takeback PROJ-1", ["takeback", "PROJ-1"]),
            ("handoff PROJ-1", ["handoff", "PROJ-1", "--confirmed"]),
            ("cleaned PROJ-1", ["cleaned", "PROJ-1"]),
            ("claim PROJ-1", ["claim", "PROJ-1"]),
            ("release PROJ-1", ["release", "PROJ-1"]),
        ):
            with self.subTest(line):
                self.assertEqual(parse(line), command)

    def test_anything_else_is_not_a_command(self):
        for line in (
            "",
            "PROJ-1",
            "hello there",
            "halt the build please",
            "handoff",
            "claim",
            "takeback --wait",
            "reconcile",
        ):
            with self.subTest(line):
                self.assertIsNone(parse(line))

    def test_a_line_typed_on_a_ticket_is_a_call_by_itself_or_else_a_message(self):
        for line, command in (
            ("halt", ["halt", "--ticket", "PROJ-1"]),
            ("Takeback", ["takeback", "PROJ-1"]),
            ("handoff", ["handoff", "PROJ-1", "--confirmed"]),
            ("cleaned", ["cleaned", "PROJ-1"]),
            ("Release Claim", ["release", "PROJ-1"]),
            ("release", ["prompt", "--", "PROJ-1", "release"]),
            ("done", ["prompt", "--", "PROJ-1", "done"]),
            ("halt the build please", ["prompt", "--", "PROJ-1", "halt the build please"]),
            ("PROJ-2 go ahead", ["prompt", "--", "PROJ-1", "PROJ-2 go ahead"]),
        ):
            with self.subTest(line):
                self.assertEqual(parse_for("PROJ-1", line), command)
        self.assertIsNone(parse_for("--all", "halt"))
        self.assertIsNone(parse_for("PROJ-1", ""))


class LineEditorTest(unittest.TestCase):
    def test_typing_correcting_and_entering(self):
        editor = LineEditor()
        self.assertIsNone(editor.feed("PROJ-1 goo"))
        self.assertIsNone(editor.feed("\x7f ahead\x1b[D\x1b[3~"))
        self.assertEqual(editor.text, "PROJ-1 go ahead")
        self.assertEqual(editor.feed("\n"), "PROJ-1 go ahead")
        self.assertEqual(editor.text, "")
        editor.feed("oops")
        editor.feed("\x15")
        self.assertEqual(editor.text, "")

    def test_a_paste_of_several_lines_is_one_message(self):
        self.assertEqual(LineEditor().feed("PROJ-1 first\nhalt\nlast\n"), "PROJ-1 first halt last")


class RunTest(ConversationCase):
    def tracked(self):
        self.hand_over("respond", "MR review")

    def test_a_message_reaches_the_agent_as_the_persons_word(self):
        self.tracked()
        self.assertIn("Sent to A-1", run(str(self.config), "A-1 go ahead, but --keep the tests"))
        [(_, event)] = inbox.pending(self.state, "A-1")
        self.assertEqual((event["text"], event["from_person"]), ("go ahead, but --keep the tests", True))

    def test_what_the_supervisor_refuses_is_reported(self):
        self.adopt()
        said = run(str(self.config), "A-1 go ahead")
        self.assertIn("Not done", said)
        self.assertIn("a person is driving", said)
        self.assertEqual(run(str(self.config), "what is this"), HELP)

    def test_a_halt_that_worked_says_so_even_when_another_ticket_is_damaged(self):
        self.tracked()
        (self.state / "sessions" / "A-0.json").write_text("{ half a fi")
        said = run(str(self.config), "halt A-1")
        self.assertTrue(said.startswith("Halted A-1. The factory keeps the ticket. But: error: reading A-0"), said)
        self.assertTrue(self.record()["halted"])

    def test_a_claim_reports_only_the_picked_tickets_own_problems(self):
        tickets = json.loads(self.tracker.read_text())["tickets"]
        more = {"repo": "portal", "labels": [READY], "assignee": ME}
        self.save({**tickets, "A-2": more, "A-3": more})
        (self.state / "sessions").mkdir(parents=True, exist_ok=True)
        (self.state / "sessions" / "A-31.json").write_text("{ half a fi")
        self.assertEqual(run(str(self.config), "claim A-3"), "Claimed A-3. Its agent starts when there is room.")
        self.config.write_text(self.config.read_text().replace('start = ["true"]', 'start = ["false"]'))
        said = run(str(self.config), "claim A-2")
        self.assertIn("Claimed A-2. Its agent starts when there is room. But: error: start A-2: ", said)
        self.assertNotIn("A-31", said)

    def test_a_ticket_can_be_taken_back_and_handed_over(self):
        self.tracked()
        run(str(self.config), "takeback A-1")
        self.assertTrue(person_drives(self.record()))
        run(str(self.config), "handoff A-1")
        self.assertFalse(person_drives(self.record()))

    def test_typing_in_the_terminal_sends_the_line_and_shows_the_answer(self):
        self.tracked()
        ours, theirs = pty.openpty()
        board = subprocess.Popen(
            [sys.executable, "-B", "-m", "factory.board", "--config", str(self.config), "--every", "0.2"],
            cwd=KIT,
            stdin=theirs,
            stdout=theirs,
            stderr=theirs,
            env={**os.environ, "CLAUDE_CONFIG_DIR": str(self.dir / "claude"), "COLUMNS": "100", "LINES": "30"},
        )
        os.close(theirs)
        seen = b""
        try:
            for wanted, then in ((b"> ", b"A-1 ship "), (b"> A-1 ship", b"it\r"), (b"Sent to A-1", b"")):
                deadline = time.time() + 20
                while wanted not in seen and time.time() < deadline:
                    seen += os.read(ours, 65536)
                self.assertIn(wanted, seen)
                os.write(ours, then)
        finally:
            board.terminate()
            board.wait(10)
            os.close(ours)
        self.assertEqual([e["text"] for _, e in inbox.pending(self.state, "A-1")], ["ship it"])


class ServerTest(ConversationCase):
    def setUp(self):
        super().setUp()
        self.hand_over("respond", "MR review")
        self.server, link = make_server(
            0,
            str(self.config),
            lambda nonce: f"<p>{nonce}</p>",
            {"cards": "<p>the cards</p>", "context/A-1": "<p>all of it</p>"}.get,
            lambda: "Checked.",
        )
        self.address = urlsplit(link)
        self.thread = threading.Thread(target=self.server.serve_forever)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.thread.join()
        self.server.server_close()
        super().tearDown()

    def ask(self, method, path, line=None, key="", **headers):
        connection = http.client.HTTPConnection(self.address.hostname, self.address.port, timeout=30)
        body = None if line is None else urlencode({"key": key, "line": line})
        connection.request(method, path, body, headers)
        response = connection.getresponse()
        text = response.read().decode()
        connection.close()
        return response, text

    def test_only_the_pages_own_script_may_run(self):
        nonces = set()
        for _ in range(2):
            response, text = self.ask("GET", self.address.path)
            nonce = text.removeprefix("<p>").removesuffix("</p>")
            self.assertIn(f"script-src 'nonce-{nonce}';", response.headers["Content-Security-Policy"])
            nonces.add(nonce)
        self.assertEqual(len(nonces), 2)
        self.assertEqual(self.ask("GET", self.address.path + "cards")[1], "<p>the cards</p>")
        self.assertEqual(self.ask("GET", self.address.path + "context/A-1")[1], "<p>all of it</p>")
        self.assertEqual(self.ask("GET", self.address.path + "context/A-2")[0].status, 404)

    def test_releasing_a_claim_says_whether_the_ticket_was_told(self):
        def turn(down):
            data = json.loads((self.dir / "tracker.json").read_text())
            (self.dir / "tracker.json").write_text(json.dumps({**data, "down": "Jira" if down else ""}))

        turn(True)
        said = self.ask("POST", self.address.path, "release claim", key="A-1")[1]
        self.assertIn("Released A-1. But its ticket still has to be told, so the factory keeps trying: error: ", said)
        turn(False)
        response, said = self.ask("POST", self.address.path, "release claim", key="A-1")
        self.assertEqual(
            (response.status, said), (200, "Released A-1. Its ai-claimed label is gone, and a comment on it says so.")
        )
        self.assertIn("holds no claim", self.ask("POST", self.address.path, "release claim", key="A-1")[1])

    def test_a_reply_keeps_its_line_breaks(self):
        self.ask("POST", self.address.path, " Two things:\r\n- rename  it\r\n- halt\r\n", key="A-1")
        self.assertEqual([e["text"] for _, e in inbox.pending(self.state, "A-1")], ["Two things:\n- rename it\n- halt"])

    def test_a_tracker_that_is_down_is_one_short_reason(self):
        data = json.loads((self.dir / "tracker.json").read_text())
        (self.dir / "tracker.json").write_text(json.dumps({**data, "down": "Jira"}))
        for line in ("claim A-2", "ready --now"):
            with self.subTest(line):
                response, said = self.ask("POST", self.address.path, line)
                self.assertEqual((response.status, said), (400, "Not done: Jira did not answer"))
        (self.dir / "tracker.json").write_text(json.dumps(data))
        self.assertEqual(self.ask("POST", self.address.path, "ready --now")[0].status, 200)

    def test_the_setup_can_be_checked_again(self):
        self.assertEqual(self.ask("POST", self.address.path, "check")[1], "Checked.")

    def test_a_line_sent_from_the_page_reaches_the_agent(self):
        response, said = self.ask("POST", self.address.path, "ship it", key="A-1")
        self.assertEqual((response.status, response.headers.get_content_type()), (200, "text/plain"))
        self.assertIn("Sent to A-1", said)
        self.assertEqual([e["text"] for _, e in inbox.pending(self.state, "A-1")], ["ship it"])

    def test_an_edited_plan_keeps_its_spaces_and_lines(self):
        item = recurring.Item(id="ab12", task="gone", repo="portal", title="Old", plan="Old.", state="new", at=1.0)
        recurring.write_item(self.state, item)
        plan = "Keep  two spaces.\n  And the indent."
        request = json.dumps({"do": "reword", "item": "ab12", "title": "New", "plan": plan})
        response, said = self.ask("POST", self.address.path, f"recur {request}")
        self.assertEqual((response.status, said), (200, "Saved."))
        self.assertEqual(recurring.read_item(self.state, "ab12")["plan"], plan)

    def test_the_bar_takes_only_what_covers_everything(self):
        for line, key, status, said in (
            ("A-1 ship it", "", 400, GLOBAL_HELP),
            ("takeback", "", 400, GLOBAL_HELP),
            ("claim --all", "", 400, GLOBAL_HELP),
            ("claim A-9", "", 400, "A-9 does not exist"),
            ("halt", "../x", 400, TICKET_HELP),
            ("halt", "", 200, "Halted all tickets"),
            ("resume", "", 200, "Resumed"),
        ):
            with self.subTest(line=line, key=key):
                response, text = self.ask("POST", self.address.path, line, key=key)
                self.assertEqual(response.status, status)
                self.assertIn(said, text)
        self.assertEqual(inbox.pending(self.state, "A-1"), [])

    def test_nothing_happens_without_the_token_or_from_another_host_name(self):
        for path, headers in (("/", {}), ("/wrong/", {}), (self.address.path, {"Host": "evil.example:80"})):
            for method, line in (("GET", None), ("POST", "halt")):
                with self.subTest(path=path, method=method):
                    self.assertEqual(self.ask(method, path, line, **headers)[0].status, 404)
        self.assertFalse((self.state / "halt.json").exists())

    def test_it_listens_on_this_machine_only(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")
