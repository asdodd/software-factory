"""The terminal in the board's page, with a stand-in for the agent's own program."""

import base64
import json
import os
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

from factory import ops, recurring_run, setup_chat, terminal
from factory.agent import Outcome
from factory.attach import attach
from factory.board_input import make_server
from factory.config import load_config
from factory.driver import FACTORY, held, hold_awake, take_back, take_hold
from factory.store import Halt, read_record, update_record, write_halt, write_record

STAND_IN = """
import os, signal, sys, tty
tty.setraw(0)
print("ran", *sys.argv[1:], os.environ.get("FACTORY_RUN", "-"), os.environ.get("GITHUB_TOKEN", "-"), end="\\r\\n",
      flush=True)
while data := os.read(0, 100):
    if data == b"q":
        break
    os.write(1, b"got " + repr(data).encode() + b" " + str(os.get_terminal_size().columns).encode() + b";")
"""

CHATTY = """
import os, signal, sys, time
def bye(*_):
    os.write(1, b"bye " * 20000)
    time.sleep(0.5)
    sys.exit()
signal.signal(signal.SIGHUP, bye)
print("ran", flush=True)
time.sleep(60)
"""


def toml(sections):
    return "".join(
        f"[{name}]\n" + "".join(f"{k} = {json.dumps(v)}\n" for k, v in values.items())
        for name, values in sections.items()
    )


class TerminalCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.state, self.control = self.dir / "state", self.dir / "control"
        self.control.mkdir(parents=True)
        self.stopped = self.dir / "stopped"
        self.settings = {}
        self.write_config()
        self.said = []
        self.terminals = terminal.Terminals(str(self.config), self.supervisor)
        self.addCleanup(self.terminals.close_all)

    def write_config(self, **supervisor):
        program = [sys.executable, "-c", STAND_IN]
        stop = f"open({str(self.stopped)!r}, 'w').write('yes')"
        self.config = self.dir / "factory.toml"
        self.config.write_text(
            toml({
                "supervisor": {"state_dir": str(self.state), "control_dir": str(self.control), **supervisor},
                "agent": {
                    "attach": [*program, "--resume", "{session}"],
                    "ops_resume": [*program, "--resume", "{session}", "-p", "{prompt}", "--disallowedTools", "Edit"],
                    "suggest": [*program, "--session-id", "{session}", "-p", "{prompt}", "--output-format", "json"],
                },
                "launcher": {"start": ["true"], "stop": [sys.executable, "-c", stop]},
            })
        )

    def supervisor(self, *words):
        self.said.append(words)
        if words[0] == "takeback":
            take_back(self.state, words[1])
        else:
            update_record(self.state, words[1], lambda r: r.update(driver=FACTORY))
        return 0

    def ticket(self, key="A-1", **record):
        write_record(self.state, key, {"key": key, "sessions": {"work": "S-1"}, **record})

    def ask(self, act, key="A-1", **more):
        return self.terminals.handle({"act": act, "key": key, **more})

    def opened(self, key="A-1", **more):
        done, said = self.ask("open", key, **more)
        self.assertTrue(done and said.get("open"), said)
        return said

    def printed(self, key, wanted):
        live = self.terminals.live[key]
        until = time.monotonic() + 10
        while wanted.encode() not in live.output:
            self.assertLess(time.monotonic(), until, bytes(live.output))
            time.sleep(0.02)
        return live.output.decode()

    def over(self, live, why):
        live.thread.join(15)
        self.assertFalse(live.thread.is_alive())
        self.assertIn(why, live.ended)
        self.assertIsNotNone(live.proc.poll())
        self.assertFalse(held(self.state, live.subject.key))


class RefusalTest(TerminalCase):
    def test_only_a_known_conversation_opens(self):
        self.ticket(sessions={})
        for key, why in (("A-1", "hasn't run"), ("B-2", "no conversation"), ("../x", "no conversation")):
            with self.subTest(key):
                done, said = self.ask("open", key)
                self.assertFalse(done)
                self.assertIn(why, said["error"])
                self.assertEqual(self.terminals.status(key), {"can": False})
        for key in (ops.KEY, setup_chat.KEY):
            self.assertEqual(self.terminals.status(key), {"can": False})
        self.assertFalse(self.ask("input", "B-2", data="ls\r")[0])
        self.assertFalse(self.ask("run", "A-1")[0])

    def test_the_request_cannot_choose_the_command(self):
        self.ticket()
        self.opened(command=["sh"], session="S-9")
        self.assertIn("ran --resume S-1", self.printed("A-1", "ran"))

    def test_the_setting_and_a_halt_refuse(self):
        self.ticket()
        self.write_config(terminal=False)
        self.assertIn("turned off", self.ask("open")[1]["error"])
        self.write_config()
        for halt in (Halt(all=True), Halt(tickets=["A-1"])):
            write_halt(self.control, halt)
            self.assertIn("halted", self.ask("open")[1]["error"])
        self.assertEqual(self.said, [])

    def test_one_drives_a_session_at_a_time(self):
        self.ticket()
        self.opened()
        other = terminal.Terminals(str(self.config), self.supervisor)
        self.assertIn("already open", other.handle({"act": "open", "key": "A-1"})[1]["error"])
        cfg = {"supervisor": {"state_dir": str(self.state)}, "launcher": {"start": [], "stop": []}}
        with self.assertRaisesRegex(SystemExit, "already open"):
            attach("A-1", cfg, self.supervisor)

    def test_a_program_of_another_shape_gets_no_narrow_terminal(self):
        self.assertIsNone(terminal.interactive(["codex", "exec", "{prompt}"], {}))
        self.assertEqual(
            terminal.interactive(["claude", "-p", "{prompt}", "--session-id", "{session}"], {"session": "S"}),
            ["claude", "--resume", "S"],
        )


class HandOverTest(TerminalCase):
    def test_a_factory_ticket_is_taken_and_handed_back(self):
        self.ticket()
        self.assertEqual(self.opened()["offer"], True)
        self.assertEqual(read_record(self.state, "A-1")["driver"], "person")
        live = self.terminals.live["A-1"]
        self.assertEqual(self.ask("close", handback=True)[1], {"said": "Handed A-1 back to the factory."})
        self.over(live, "Closed")
        self.assertEqual(self.said, [("takeback", "A-1"), ("handoff", "A-1", "--confirmed")])

    def test_the_persons_own_is_not_offered_and_a_kept_one_stays_theirs(self):
        self.ticket(driver="person", chat="S-1")
        self.assertEqual(self.opened()["offer"], False)
        self.ask("close", handback=True)
        self.ticket()
        self.opened()
        self.ask("close")
        self.assertEqual(self.said, [("takeback", "A-1")])

    def test_a_running_agent_is_stopped_only_when_the_person_says_so(self):
        self.ticket()
        awake, asleep = threading.Event(), threading.Event()

        def run():
            with hold_awake(self.state, "A-1", "work"):
                awake.set()
                while not self.stopped.exists() and not asleep.is_set():
                    time.sleep(0.02)

        agent = threading.Thread(target=run)
        agent.start()
        self.addCleanup(agent.join)
        self.addCleanup(asleep.set)
        awake.wait()
        self.assertEqual(self.ask("open"), (True, {"open": False, "running": True}))
        self.assertEqual((self.said, self.stopped.exists()), ([], False))
        self.opened(stop=True)
        self.assertTrue(self.stopped.exists())

    def test_check_operations_keeps_its_limits_and_is_not_run_while_open(self):
        ops.command(self.state, {"do": "start", "text": "Why?"})
        ops.begin(self.state, ops.read(self.state)["id"], "S-ops")
        said = self.opened(ops.KEY)
        self.assertEqual((said["narrow"], said["offer"]), (True, True))
        shown = self.printed(ops.KEY, "ran")
        self.assertIn("ran --resume S-ops --disallowedTools Edit,Bash(gh pr merge *)", shown)
        self.assertIn(f" {ops.KEY} -", shown)
        launcher = mock.Mock()
        ops.tend(self.state, False, launcher)
        launcher.start.assert_not_called()
        self.ask("input", ops.KEY, data="a!b\x1b[Z")
        self.assertIn("got b'ab'", self.printed(ops.KEY, "got"))
        self.ask("close", ops.KEY, handback=False)
        self.assertTrue(ops.read(self.state)["stopped"])

    def test_the_setup_conversation_opens_on_its_last_run(self):
        setup_chat.keep_session(self.state, "S-set")
        self.opened(setup_chat.KEY)
        self.assertIn("ran --resume S-set", self.printed(setup_chat.KEY, "ran"))

    def test_each_topic_of_the_setup_has_its_own(self):
        setup_chat.keep_session(self.state, "S-repos", "repos")
        self.assertEqual(self.terminals.status(setup_chat.KEY), {"can": False})
        self.assertEqual(self.opened("SETUP-repos")["narrow"], True)
        self.assertIn("ran --resume S-repos", self.printed("SETUP-repos", "ran"))
        self.assertTrue(held(self.state, "SETUP-repos"))


class NarrowRunTest(TerminalCase):
    """The runs of the check of operations and of the setup, against the terminal on the same session."""

    def runs(self):
        cfg = load_config(self.config)
        yield ops.KEY, recurring_run.Recurring("ops", cfg, self.dir, str(self.config)).operations
        yield "SETUP-repos", setup_chat.Talk(cfg, self.dir, str(self.config), "repos").turn

    def ask_both(self):
        ops.command(self.state, {"do": "start", "text": "Why?"})
        setup_chat._say(self.state, "person", "Add a repo.", asked=1.0, topic="repos")

    def test_a_run_does_not_start_while_a_terminal_has_the_session(self):
        self.ask_both()
        with mock.patch.object(recurring_run, "launch") as launch:
            for key, run in self.runs():
                with self.subTest(key), take_hold(self.state, key):
                    run()
        launch.assert_not_called()

    def test_a_run_holds_the_session_and_a_failed_first_one_leaves_nothing_to_open(self):
        self.ask_both()
        for key, run in self.runs():
            with self.subTest(key):
                during = []

                def launch(*args, key=key, during=during):
                    during.append(held(self.state, key))
                    return Outcome(1, "it broke")

                with mock.patch.object(recurring_run, "launch", launch), redirect_stdout(StringIO()):
                    run()
                self.assertEqual(during, [True])
                self.assertFalse(held(self.state, key))
                self.assertEqual(self.terminals.status(key), {"can": False})
                self.assertIn("hasn't run", self.ask("open", key)[1]["error"])


class ProgramTest(TerminalCase):
    def setUp(self):
        super().setUp()
        self.ticket()

    def test_typing_size_and_no_token(self):
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": "s3cret"}):
            self.write_config()
            self.config.write_text(self.config.read_text() + '[code]\nkind = "github"\n')
            self.opened()
        self.assertIn("ran --resume S-1 - -", self.printed("A-1", "ran"))
        self.assertTrue(self.ask("resize", cols=101, rows=30)[0])
        self.assertFalse(self.ask("resize", cols=0, rows=30)[0])
        self.ask("input", data="!\x03")
        self.assertIn("101;", self.printed("A-1", "101;"))

    def test_one_that_still_prints_while_it_ends_closes_and_opens_again(self):
        self.config.write_text(self.config.read_text().replace(json.dumps(STAND_IN), json.dumps(CHATTY)))
        self.opened()
        self.printed("A-1", "ran")
        first = self.terminals.live["A-1"]
        self.addCleanup(first.proc.kill)
        closing = threading.Thread(target=self.ask, args=("close",), daemon=True)
        closing.start()
        while "A-1" in self.terminals.live:
            time.sleep(0.01)
        self.opened()
        self.assertIsNot(self.terminals.live["A-1"], first)
        closing.join(10)
        self.assertFalse(closing.is_alive())
        self.assertEqual(first.proc.returncode, 0)

    def test_it_ends_with_the_program(self):
        self.opened()
        live = self.terminals.live["A-1"]
        self.printed("A-1", "ran")
        frames = self.terminals.read("A-1")
        self.ask("input", data="q")
        got = list(frames)
        self.assertEqual(got[-1], {"end": "The agent program ended.", "offer": True})
        self.assertIn(b"ran", b"".join(base64.b64decode(f.get("data", "")) for f in got))
        self.over(live, "program ended")

    def test_halt_all_and_the_factory_taking_over_end_it(self):
        for why, happens in (
            ("halted", lambda: write_halt(self.control, Halt(all=True))),
            ("factory has the ticket", lambda: update_record(self.state, "A-1", lambda r: r.update(driver=FACTORY))),
        ):
            with self.subTest(why):
                write_halt(self.control, Halt())
                self.ticket()
                self.opened()
                live = self.terminals.live["A-1"]
                happens()
                self.over(live, why)

    def test_a_closed_page_ends_it(self):
        with mock.patch.object(terminal, "LEFT_SECONDS", 0.5):
            self.opened()
            live = self.terminals.live["A-1"]
            frames = self.terminals.read("A-1")
            next(frames)
            time.sleep(1.5)
            self.assertEqual(live.ended, "")
            frames.close()
            self.over(live, "no page")


class PageTest(TerminalCase):
    def setUp(self):
        super().setUp()
        self.ticket()
        server, self.link = make_server(0, str(self.config), str, {}.get, terminals=self.terminals)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.origin = "/".join(self.link.split("/")[:3])

    def post(self, path="terminal", link=None, **headers):
        body = json.dumps({"act": "close", "key": "A-1"}).encode()
        asked = urllib.request.Request((link or self.link) + path, body, {"Origin": self.origin, **headers})
        if not asked.get_header("Origin"):
            asked.remove_header("Origin")
        try:
            with urllib.request.urlopen(asked, timeout=10) as reply:
                return reply.status
        except urllib.error.HTTPError as e:
            return e.code

    def test_it_takes_only_the_pages_own_requests(self):
        self.assertEqual(self.post(), 200)
        self.assertEqual(self.post(link=f"{self.origin}/wrong/"), 404)
        self.assertEqual(self.post(Origin="http://evil.example"), 404)
        self.assertEqual(self.post(Origin=""), 404)
        self.assertEqual(self.post(Host="evil.example"), 404)
        self.assertEqual(self.post("", Origin="http://evil.example"), 404)


if __name__ == "__main__":
    unittest.main()
