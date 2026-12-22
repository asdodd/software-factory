"""The board's text entry, through a real terminal, real HTTP requests and the real supervisor."""

import http.client
import os
import pty
import subprocess
import sys
import threading
import time
import unittest
from urllib.parse import urlencode, urlsplit

from factory import inbox
from factory.board_input import HELP, LineEditor, make_server, parse, run
from factory.driver import person_drives
from tests.test_conversations import ConversationCase
from tests.test_simulation import KIT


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
        ):
            with self.subTest(line):
                self.assertEqual(parse(line), command)

    def test_anything_else_is_not_a_command(self):
        for line in ("", "PROJ-1", "hello there", "halt the build please", "handoff", "takeback --wait", "reconcile"):
            with self.subTest(line):
                self.assertIsNone(parse(line))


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

    def test_a_ticket_can_be_taken_back_and_handed_over(self):
        self.tracked()
        run(str(self.config), "takeback A-1")
        self.assertTrue(person_drives(self.record()))
        run(str(self.config), "handoff A-1")
        self.assertFalse(person_drives(self.record()))

    def test_typing_in_the_terminal_sends_the_line_and_shows_the_answer(self):
        self.tracked()
        ours, theirs = pty.openpty()
        board = subprocess.Popen([sys.executable, "-B", "-m", "factory.board", "--config", str(self.config),
                                  "--every", "0.2"], cwd=KIT, stdin=theirs, stdout=theirs, stderr=theirs,
                                 env={**os.environ, "COLUMNS": "100", "LINES": "30"})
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
        self.server, link = make_server(0, str(self.config), lambda: "<p>the cards</p>")
        self.address = urlsplit(link)
        self.thread = threading.Thread(target=self.server.serve_forever)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.thread.join()
        self.server.server_close()
        super().tearDown()

    def ask(self, method, path, line=None, **headers):
        connection = http.client.HTTPConnection(self.address.hostname, self.address.port, timeout=30)
        body = None if line is None else urlencode({"line": line})
        connection.request(method, path, body, headers)
        response = connection.getresponse()
        text = response.read().decode()
        connection.close()
        return response, text

    def test_the_page_has_a_text_entry_and_the_cards(self):
        response, text = self.ask("GET", self.address.path)
        self.assertEqual(response.status, 200)
        self.assertIn('name="line"', text)
        self.assertNotIn("http-equiv=\"refresh\"", text)
        self.assertEqual(self.ask("GET", self.address.path + "cards")[1], "<p>the cards</p>")

    def test_a_line_sent_from_the_page_reaches_the_agent(self):
        response, _ = self.ask("POST", self.address.path, "A-1 ship it")
        self.assertEqual((response.status, response.headers["Location"]), (303, self.address.path))
        self.assertEqual([e["text"] for _, e in inbox.pending(self.state, "A-1")], ["ship it"])
        self.assertIn("Sent to A-1", self.ask("GET", self.address.path)[1])

    def test_nothing_happens_without_the_token_or_from_another_host_name(self):
        for path, headers in (("/", {}), ("/wrong/", {}), (self.address.path, {"Host": "evil.example:80"})):
            for method, line in (("GET", None), ("POST", "halt")):
                with self.subTest(path=path, method=method):
                    self.assertEqual(self.ask(method, path, line, **headers)[0].status, 404)
        self.assertFalse((self.state / "halt.json").exists())

    def test_it_listens_on_this_machine_only(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")
