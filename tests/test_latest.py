"""Each agent's latest message on the board, from logs in the form Claude Code writes them."""

import json
import os
import pty
import re
import subprocess
import sys
import time
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

from factory import board, latest
from factory.driver import hold_awake
from factory.store import read_record, update_record, write_record
from tests.test_board import KIT, NOW, BoardCase

CHAT = "11111111-aaaa-4bbb-8ccc-000000000001"
REVIEW = "11111111-aaaa-4bbb-8ccc-000000000002"


def entry(text, at=NOW - 180, kind="assistant", block="text", **more):
    stamp = datetime.fromtimestamp(at, UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    return json.dumps({
        "type": kind,
        "isSidechain": False,
        "timestamp": stamp,
        "message": {"role": kind, "content": [{"type": block, block: text}]},
        **more,
    })


class LatestCase(BoardCase):
    def setUp(self):
        super().setUp()
        self.logs = self.dir / "claude" / "projects"
        codex = mock.patch.dict(os.environ, {"CODEX_HOME": str(self.dir / "codex")})
        codex.start()
        self.addCleanup(codex.stop)

    def codex(self, session, *lines, suffix=""):
        path = (
            self.dir
            / "codex"
            / "sessions"
            / "2026"
            / "12"
            / "25"
            / f"rollout-2026-12-25T10-00-00-{session}{suffix}.jsonl"
        )
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(lines) + "\n")
        return path

    def log(self, session, *lines, end="\n"):
        path = self.logs / "-home-me-kit" / f"{session}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(lines) + end)
        return path

    def text(self, *sessions):
        found = latest.latest(self.logs, sessions)
        return found and found.text


class ReadTest(LatestCase):
    def test_only_what_the_agent_wrote_to_the_person_counts(self):
        self.log(
            CHAT,
            entry("The tests pass."),
            entry("hidden", block="thinking"),
            entry("ls", block="tool_use"),
            entry("a helper's words", isSidechain=True),
            entry("my words", kind="user"),
            '{"type": "last-prompt", "note": "assistant"}',
        )
        self.assertEqual(self.text(CHAT), "The tests pass.")

    def test_a_line_still_being_written_or_broken_is_passed_over(self):
        self.log(
            CHAT, entry("whole"), '["assistant"]', '{"type": "assistant", "message": null}', entry("half")[:-20], end=""
        )
        self.assertEqual(self.text(CHAT), "whole")

    def test_a_new_message_shows_without_a_restart(self):
        path = self.log(CHAT, entry("first"))
        self.assertEqual(self.text(CHAT), "first")
        with open(path, "a") as f:
            f.write(entry("second") + "\n")
        self.assertEqual(self.text(CHAT), "second")

    def test_a_long_log_is_read_from_its_end(self):
        self.log(CHAT, entry("old"), entry("x" * latest.TAIL, kind="user"), entry("new"))
        self.assertEqual(self.text(CHAT), "new")

    def test_the_newest_of_several_sessions_wins(self):
        self.log(CHAT, entry("built it", at=NOW - 600))
        self.log(REVIEW, entry("found a bug", at=NOW - 60))
        self.assertEqual(self.text(CHAT, REVIEW, None), "found a bug")

    def test_a_session_name_cannot_reach_other_files(self):
        self.log(CHAT, entry("private"))
        for session in ("*", "../*/" + CHAT, "", None, 7):
            with self.subTest(session=session):
                self.assertIsNone(self.text(session))


def said(text, at=NOW - 180, role="assistant", **payload):
    """A message in the form Codex saves it in a session's rollout."""
    stamp = datetime.fromtimestamp(at, UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    content = [{"type": "output_text" if role == "assistant" else "input_text", "text": text}]
    payload = {"type": "message", "role": role, "content": content, **payload}
    return json.dumps({"timestamp": stamp, "ordinal": 3, "type": "response_item", "payload": payload})


class CodexTest(LatestCase):
    def test_the_board_shows_the_agents_latest_message(self):
        self.codex(
            CHAT,
            json.dumps({"timestamp": "2026-12-25T10:00:00.000Z", "type": "session_meta", "payload": {"id": CHAT}}),
            said("Tests pass.\n\nOpening the MR."),
            said("thanks, assistant", role="user"),
            said("rules for the assistant", role="developer"),
            said("", type="function_call", name="shell", arguments="{}"),
        )
        self.track("A-1", sessions={"work": CHAT})
        found = board.cards(self.src, NOW, self.logs)
        self.assertIn("Agent, 3m ago: Tests pass. Opening the MR.", board.as_text(found, NOW, 200))

    def test_the_full_context_opens_without_what_codex_itself_sent_as_the_user(self):
        self.codex(
            CHAT,
            said("# AGENTS.md instructions for /kit\n\n<INSTRUCTIONS>\nrules\n</INSTRUCTIONS>", NOW - 100, "user"),
            said("<environment_context>\n<cwd>/kit</cwd>\n</environment_context>", NOW - 99, "user"),
            said("Factory wake for A-1", NOW - 90, "user"),
            said("Built it.", NOW - 80),
            said("<b>go</b> on", NOW - 70, "user"),
        )
        self.codex(CHAT, said("After a revert.", NOW - 10), suffix=f"_{REVIEW}")
        turns = latest.conversation(self.logs, {"work": CHAT})
        self.assertEqual(
            [(who, message.text) for who, message in turns],
            [
                ("Factory", "Factory wake for A-1"),
                ("Agent", "Built it."),
                ("You", "<b>go</b> on"),
                ("Agent", "After a revert."),
            ],
        )
        self.track("A-1", sessions={"work": CHAT})
        with mock.patch.object(board, "logs_dir", lambda: self.logs):
            page = board._context(self.src, "A-1", NOW)
        self.assertIn("Built it.", page)
        self.assertNotIn("environment_context", page)

    def test_only_the_tags_codex_sends_are_left_out(self):
        own = (
            "<user_shell_command>\n<command>ls</command>\n</user_shell_command>",
            "<skill>\n<name>pr</name>\n</skill>",
            '<codex_internal_context source="goal">\nx\n</codex_internal_context>',
            '<hook_prompt hook_run_id="1">x</hook_prompt>',
            "<external_ci>red</external_ci>",
        )
        typed = ("<b>go</b>", "<div>fix this</div>", "<skills>which?</skills>")
        self.codex(CHAT, *(said(text, NOW - 100 + n, "user") for n, text in enumerate(own + typed)))
        self.assertEqual([message.text for _, message in latest.conversation(self.logs, {"work": CHAT})], list(typed))

    def test_an_unknown_shape_shows_nothing_and_breaks_nothing(self):
        stamp = '"timestamp": "2026-12-25T10:00:00.000Z"'
        self.codex(
            CHAT,
            '["assistant"]',
            '"assistant"',
            '{"type": "response_item", "payload": "assistant"}',
            f'{{{stamp}, "type": "response_item", "payload": {{"type": "message", "role": "assistant"}}}}',
            f'{{{stamp}, "type": "response_item", "payload": {{"type": "message", "role": "assistant", "content":'
            " 7}}",
            said("x").replace('"timestamp": "', '"timestamp": "not a time '),
            said("x").replace('"text": "x"', '"text": ["assistant"]'),
            said("x").replace("response_item", "a_new_kind"),
            "[" * 100_000 + '"assistant"',
        )
        self.assertIsNone(self.text(CHAT))
        self.assertEqual(latest.conversation(self.logs, {"work": CHAT}), [])
        self.track("A-1", sessions={"work": CHAT})
        self.assertEqual(board.cards(self.src, NOW, self.logs), board.cards(self.src, NOW))


def calls(*given, at=NOW - 180, say=""):
    """A line of the agent's with tool calls, after what it wrote in the same line."""
    blocks = [{"type": "text", "text": say}] if say else []
    blocks += [{"type": "tool_use", "name": name, "input": put} for name, put in given]
    return json.dumps({**json.loads(entry("", at)), "message": {"content": blocks}})


def step(description, at=NOW - 180):
    return calls(("Bash", {"command": "cat secret", "description": description}), at=at)


def result(text, at=NOW - 180):
    content = [{"type": "tool_result", "content": text}]
    return json.dumps({**json.loads(entry("", at, "user")), "message": {"content": content}})


def codex_call(kind, at=NOW - 180, **payload):
    stamp = datetime.fromtimestamp(at, UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    return json.dumps({"timestamp": stamp, "type": "response_item", "payload": {"type": kind, **payload}})


class HistoryTest(LatestCase):
    def turns(self, sessions, earlier=()):
        found = latest.conversation(self.logs, sessions, earlier)
        return [(who, message.text, message.step) for who, message in found]

    def test_every_step_and_message_stays_in_order_without_commands_or_output(self):
        self.log(
            CHAT,
            calls(("Read", {"file_path": "/a/b.py"}), at=NOW - 90, say="Looking."),
            result("the file's text", NOW - 89),
            step("Run the tests", NOW - 80),
            result("output", NOW - 79),
            entry("One fails.", NOW - 70),
            calls(
                ("Grep", {"pattern": "password"}), ("Bash", {"command": "ls", "description": "List files"}), at=NOW - 60
            ),
        )
        self.assertEqual(
            self.turns({"work": CHAT}),
            [
                ("Agent", "Looking.", False),
                ("Agent", "Read b.py", True),
                ("Agent", "Run the tests", True),
                ("Agent", "One fails.", False),
                ("Agent", "Grep", True),
                ("Agent", "List files", True),
            ],
        )

    def test_codex_steps_show_a_name_and_a_patchs_files_only(self):
        patch = "*** Begin Patch\n*** Update File: src/a.py\n+secret\n*** Add File: b.py\n*** End Patch"
        self.codex(
            CHAT,
            said("Looking.", NOW - 90),
            codex_call("function_call", NOW - 80, name="exec_command", arguments='{"cmd": "cat secret"}'),
            codex_call("function_call_output", NOW - 79, output="secret"),
            codex_call("custom_tool_call", NOW - 70, name="apply_patch", input=patch),
            codex_call("local_shell_call", NOW - 60, action={"command": ["cat", "secret"]}),
        )
        self.assertEqual(
            self.turns({"work": CHAT}),
            [
                ("Agent", "Looking.", False),
                ("Agent", "exec_command", True),
                ("Agent", "apply_patch a.py, b.py", True),
                ("Agent", "local_shell", True),
            ],
        )
        self.assertEqual(latest.doing(self.logs, CHAT).text, "local_shell")

    def test_a_replaced_session_of_a_role_is_still_there(self):
        old, new = "11111111-aaaa-4bbb-8ccc-000000000003", "11111111-aaaa-4bbb-8ccc-000000000004"
        self.log(old, entry("First review.", NOW - 90), step("Read the diff", NOW - 85))
        self.log(new, entry("Second review.", NOW - 20))
        self.log(CHAT, entry("Fixed it.", NOW - 50))
        self.track("A-1", sessions={"work": CHAT, "review": old})
        update_record(self.state, "A-1", lambda r: r["sessions"].update(review=new))
        with mock.patch.object(board, "logs_dir", lambda: self.logs):
            page = board._context(self.src, "A-1", NOW)
        places = [page.index(t) for t in ("First review.", "Read the diff", "Fixed it.", "Second review.")]
        self.assertEqual(places, sorted(places))
        self.assertEqual(page.count('data-who="Reviewer"'), 2)

    def test_a_record_written_whole_keeps_the_chat_it_replaces(self):
        self.track("A-1", chat=CHAT)
        write_record(self.state, "A-1", {**read_record(self.state, "A-1"), "chat": REVIEW})
        write_record(self.state, "A-1", {"key": "A-1", "chat": REVIEW})
        self.assertEqual(read_record(self.state, "A-1")["had_sessions"], [["chat", CHAT], ["chat", REVIEW]])

    def test_lines_copied_into_a_second_log_show_once(self):
        first = entry("Built it.", NOW - 90)
        self.log(CHAT, first)
        self.log(REVIEW, first, entry("Then more.", NOW - 80))
        self.assertEqual([t[1] for t in self.turns({"work": REVIEW}, [("work", CHAT)])], ["Built it.", "Then more."])

    def test_a_log_is_read_again_only_after_it_changed(self):
        path = self.log(CHAT, entry("first"))
        self.turns({"work": CHAT})
        with mock.patch.object(Path, "read_bytes", side_effect=AssertionError("read again")):
            self.assertEqual(self.turns({"work": CHAT}), [("Agent", "first", False)])
        with open(path, "a") as f:
            f.write(step("Next") + "\n")
        self.assertEqual(self.turns({"work": CHAT})[-1], ("Agent", "Next", True))

    def test_steps_in_a_row_fold_together_and_the_newest_is_marked(self):
        self.log(CHAT, step("Old one", time.time() - 600), entry("Now again.", time.time() - 500))
        self.track("A-1", sessions={"work": CHAT})
        with hold_awake(self.state, "A-1", "work"):
            now = time.time()
            with open(self.logs / "-home-me-kit" / f"{CHAT}.jsonl", "a") as f:
                f.write(step("Read it", now + 1) + "\n" + step("Run <it>", now + 2) + "\n")
            with mock.patch.object(board, "logs_dir", lambda: self.logs):
                page = board._context(self.src, "A-1", now + 3)
        folds = re.findall(r'<details class="steps"[^>]*><summary><p>(.*?)</p>', page)
        self.assertEqual(folds, ["Agent: 1 Step", "Agent: 2 Steps, doing now: Run &lt;it&gt;"])
        self.assertLess(page.index('data-md-inline="Read it"'), page.index('data-md-inline="Run &lt;it&gt;"'))
        self.assertNotIn("cat secret", page)


class BoardTest(LatestCase):
    def shown(self, *lines, **record):
        self.log(CHAT, *lines)
        self.track("A-1", **{"sessions": {"work": CHAT}, **record})
        return board.cards(self.src, NOW, self.logs)

    def test_both_views_show_the_message_and_its_age(self):
        for record in ({}, {"driver": "person", "sessions": {}, "chat": CHAT}):
            with self.subTest(record=record):
                found = self.shown(entry("Tests pass.\n\nOpening the MR."), **record)
                self.assertIn("Agent, 3m ago: Tests pass. Opening the MR.", board.as_text(found, NOW, 200))
                self.assertIn("Tests pass. Opening the MR.</p>", board.as_html(found, NOW, 5))

    def test_a_long_or_hostile_message_stays_short_and_inert(self):
        found = self.shown(entry("<script>x</script>\x1b[2J" + "word " * 500))
        self.assertLessEqual(len(found[0].said), board.SAID_CHARS)
        self.assertTrue(found[0].said.endswith("…"))
        self.assertNotIn("\x1b", board.as_text(found, NOW, 80))
        self.assertNotIn("<script", board.as_html(found, NOW, 5))

    def test_a_working_agent_shows_what_it_does_now_even_when_it_wrote_nothing(self):
        def call(**given):
            return {"type": "tool_use", "name": "Bash", "input": given}

        def did(at, *calls):
            return json.dumps({**json.loads(entry("", at)), "message": {"content": list(calls)}})

        self.log(CHAT, entry("Built it.", time.time() - 600))
        self.track("A-1", sessions={"work": CHAT, "review": REVIEW})
        with hold_awake(self.state, "A-1", "review"):
            now = time.time()
            for lines, shown in (
                ([did(now - 900, call(description="An earlier run"))], ""),
                ([did(now + 1, call(command="x", description="Run <all> the tests"))], "Run <all> the tests"),
                ([did(now + 1, {"type": "tool_use", "name": "Read", "input": {"file_path": "/a/b.py"}})], "Read b.py"),
                ([did(now + 1, call(command="ls")), entry("Done.", now + 2)], ""),
            ):
                with self.subTest(shown=shown):
                    self.log(REVIEW, *lines)
                    found = board.cards(self.src, NOW, self.logs)
                    self.assertEqual(found[0].doing, shown and f"Reviewer, doing now: {shown}")
                    self.assertIn(found[0].doing, " ".join(board.as_text(found, NOW, 200).split()))
        self.assertIn("Reviewer, ", board.as_text(found, NOW, 200))
        self.assertEqual(board.cards(self.src, NOW, self.logs)[0].doing, "")

    def test_no_log_or_an_unreadable_one_leaves_the_card_as_it_was(self):
        self.track("A-1", sessions={"work": CHAT})
        self.assertEqual(board.cards(self.src, NOW, self.logs), board.cards(self.src, NOW))
        self.track("A-1", sessions=["odd"])
        self.assertEqual(dict(board.cards(self.src, NOW, self.logs)[0].facts)["Stages"], "Done: build; Next: test")
        (self.logs / "-home-me-kit" / f"{CHAT}.jsonl").mkdir(parents=True)
        self.track("A-1", sessions={"work": CHAT})
        self.assertEqual(board.cards(self.src, NOW, self.logs)[0].said, "")


class WhereItShowsTest(LatestCase):
    """Only a person's screen shows messages: an agent could read a file or piped output unchecked."""

    def setUp(self):
        super().setUp()
        self.log(CHAT, entry("only for a person"))
        self.track("A-1", sessions={"work": CHAT})
        self.command = [sys.executable, "-B", "-m", "factory.board", "--config", self.config()]
        self.env = {**os.environ, "CLAUDE_CONFIG_DIR": str(self.logs.parent), "COLUMNS": "100", "LINES": "40"}

    def test_a_file_and_piped_output_leave_it_out(self):
        for extra in ([], ["--once"], ["--html", "--once"]):
            with self.subTest(extra=extra):
                done = subprocess.run([*self.command, *extra], cwd=KIT, env=self.env, capture_output=True, text=True)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertNotIn("only for a person", done.stdout)
        page = (self.state / "board.html").read_text()
        self.assertIn("A-1", page)
        self.assertNotIn("only for a person", page)

    def test_a_terminal_shows_it(self):
        ours, theirs = pty.openpty()
        shown = subprocess.Popen(self.command, cwd=KIT, env=self.env, stdin=theirs, stdout=theirs, stderr=theirs)
        os.close(theirs)
        seen, deadline = b"", time.time() + 20
        try:
            while b"only for a person" not in seen and time.time() < deadline:
                seen += os.read(ours, 65536)
        finally:
            shown.terminate()
            shown.wait(10)
            os.close(ours)
        self.assertIn(b"only for a person", seen)

    def test_the_served_page_shows_it(self):
        pages = []

        def serve(port, config, page, views, *_):
            pages.append(views("cards"))
            raise KeyboardInterrupt

        with (
            mock.patch.dict(os.environ, self.env),
            mock.patch.object(board, "make_server", serve),
            mock.patch("builtins.print"),
        ):
            board.main([*self.command[4:], "--serve"])
        self.assertIn("only for a person", pages[0])

    def test_the_page_opens_in_the_browser_unless_told_not_to_or_over_ssh(self):
        server = mock.MagicMock()
        server.serve_forever.side_effect = KeyboardInterrupt
        here = {k: v for k, v in os.environ.items() if k != "SSH_CONNECTION"}
        opens = [mock.call("http://the-link/")]
        for flags, env, opened in (
            ([], here, opens),
            (["--no-open"], here, []),
            ([], {**here, "SSH_CONNECTION": "x"}, []),
        ):
            with (
                self.subTest(flags=flags, opened=opened),
                mock.patch.dict(os.environ, env, clear=True),
                mock.patch.object(board, "make_server", return_value=(server, "http://the-link/")),
                mock.patch("factory.needed.missing", return_value=[]),
                mock.patch("webbrowser.open") as browser,
                mock.patch("builtins.print"),
            ):
                board.main([*self.command[4:], "--serve", *flags])
                self.assertEqual(browser.mock_calls, opened)


if __name__ == "__main__":
    unittest.main()
