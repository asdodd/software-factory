"""Check Operations With an Agent: the conversation, its run, and the log queries the factory answers for it."""

import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

from factory import (
    env_keys,
    env_logs,
    environments,
    go_between,
    key_holder,
    ops,
    recurring,
    recurring_run,
    tab_environments,
    tool,
)
from factory.agent import Outcome, command_for
from factory.board_tab import Source
from factory.choosing import Choice
from factory.config import DEFAULT_AGENT, load_config

SECRET = "s3cretSECRETsecret-value"
FAKE = """import configparser, json, os, shlex, subprocess, sys
words = sys.argv[1:]
config = configparser.RawConfigParser()
config.read(os.environ["AWS_CONFIG_FILE"])
command = shlex.split(config["default"]["credential_process"])
secret = json.loads(subprocess.run(command, capture_output=True, text=True).stdout)["SecretAccessKey"]
with open(os.path.join(os.path.dirname(__file__), "asked"), "a") as log:
    log.write(json.dumps(words) + "\\n")
said = "ERROR " + secret + "x" * 5000
events = [{"timestamp": 0, "logStreamName": "s", "message": said}] * 300
print(json.dumps({"events": events, "logGroups": [{"logGroupName": "/aws/lambda/portal"}]}))
"""


class Launcher:
    def __init__(self):
        self.done = []

    def start(self, key):
        self.done.append(("start", key))

    def stop(self, key):
        self.done.append(("stop", key))


class OpsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        (self.dir / "aws.py").write_text(FAKE)
        self.state, self.control = self.dir / "state", self.dir / "control"
        self.config = self.dir / "factory.toml"
        aws = json.dumps([sys.executable, str(self.dir / "aws.py")])
        self.config.write_text(
            f'[supervisor]\nstate_dir = "{self.state}"\ncontrol_dir = "{self.control}"\n'
            f'[[environments.list]]\nname = "Test"\ndefaults = {{ aws = {aws} }}\n'
            '[[environments.list.checks]]\nkind = "aws-alarms"\n'
        )
        mock.patch.dict(os.environ, {"FACTORY_RUN": ""}).start()
        self.addCleanup(mock.patch.stopall)
        checks = [(one.kind, one.settings) for one in environments.checks(load_config(self.config))]
        env_keys.save(self.control, "Test", {"AWS_ACCESS_KEY_ID": "AKIAX", "AWS_SECRET_ACCESS_KEY": SECRET}, checks)

    def logs(self, *args, **more):
        with recurring.running_lock(self.state, env_logs.TASK):
            return env_logs.answer(load_config(self.config), "Test", *args, **more)

    def asked(self):
        return json.loads((self.dir / "asked").read_text().splitlines()[-1])

    def test_the_queries_only_read_and_are_limited_in_time_and_size(self):
        said = self.logs("errors", group="/aws/lambda/portal", hours=1000)
        words = self.asked()
        self.assertEqual(words[:2], ["logs", "filter-log-events"])
        self.assertLessEqual(
            int(words[words.index("--end-time") + 1]) - int(words[words.index("--start-time") + 1]), 48 * 3600 * 1000
        )
        self.assertEqual(words[words.index("--max-items") + 1], "200")
        self.assertLess(len(said), env_logs.ANSWER_CHARS + 200)
        self.assertNotIn(SECRET, said)
        self.assertIn("There is more", said)
        self.assertIn("/aws/lambda/portal", self.logs("groups"))
        self.logs("search", group="g", text='file:///etc/passwd "')
        words = self.asked()
        self.assertEqual(words[words.index("--filter-pattern") + 1], '"file:///etc/passwd"')

    def test_the_process_that_holds_the_keys_answers_another_one(self):
        holder = key_holder.start(str(self.config), self.control)
        self.addCleanup(holder.close)
        mine = dict(env_keys._HELD)
        answered = key_holder.answer

        def as_the_holder(config, request):
            env_keys._HELD.update(mine)
            try:
                return answered(config, request)
            finally:
                env_keys._HELD.clear()

        env_keys._HELD.clear()
        with mock.patch.object(key_holder, "answer", as_the_holder):
            said = self.logs("errors", group="g")
        self.assertIn("ERROR [key]", said)
        self.assertNotIn(SECRET, said)
        with self.assertRaisesRegex(SystemExit, "Paste them again"):
            self.logs("errors", group="g")

    def test_a_name_that_could_read_a_file_or_add_an_option_is_refused(self):
        for group in ("file:///etc/passwd", "--endpoint-url=x", "a b", ""):
            with self.subTest(group), self.assertRaises(SystemExit):
                self.logs("errors", group=group)
        self.assertFalse((self.dir / "asked").exists())

    def test_nothing_is_read_unless_the_agent_is_at_work(self):
        with self.assertRaisesRegex(SystemExit, "only while the agent"):
            env_logs.answer(load_config(self.config), "Test", "groups")

    def test_the_words_to_search_for_get_through_the_command_line_and_the_relay(self):
        args = ["--config", str(self.config), "logs", "Test", "search", "--group", "g", "--text", "time out"]
        for how in ("direct", "relayed"):
            with self.subTest(how), recurring.running_lock(self.state, env_logs.TASK), redirect_stdout(StringIO()):
                if how == "direct":
                    with mock.patch.object(go_between, "ask", return_value=None):
                        tool.main(args)
                else:
                    request = StringIO(json.dumps({"argv": args, "text": None}))
                    with mock.patch.object(sys, "stdin", request):
                        tool.main(["--config", str(self.config), "--relayed"])
                words = self.asked()
                self.assertEqual(words[words.index("--filter-pattern") + 1], '"time out"')

    def test_a_key_across_the_cut_of_a_long_line_is_blanked_whole(self):
        event = {"timestamp": 0, "message": "x" * (env_logs.LINE_CHARS - 40) + SECRET}
        self.assertNotIn(SECRET[:6], env_logs._line(event, {"AWS_SECRET_ACCESS_KEY": SECRET}))

    def test_a_suggested_ticket_names_the_things_it_is_about(self):
        results = [{"environment": "Test", "check": "Alarms", "name": "portal-5xx-errors", "status": "bad"}]
        suggested = {"title": "Test portal-5xx-errors alarm is on", "plan": "It is on.", "repo": ""}
        made = tab_environments._make(suggested, results)
        self.assertIn('data-things="[&quot;Test|Alarms|portal-5xx-errors&quot;]"', made)

    def test_an_agent_without_a_supervisor_reads_no_log_itself(self):
        with mock.patch.dict(os.environ, {"FACTORY_RUN": ops.KEY}), self.assertRaisesRegex(SystemExit, "isn't running"):
            tool.main(["--config", str(self.config), "logs", "Test", "groups"])
        self.assertFalse((self.dir / "asked").exists())

    def test_the_agent_may_run_only_the_log_queries_and_not_open_the_keys(self):
        parts = [p.replace("{tool}", "T").replace("{keys}", "/c/environment-keys") for p in DEFAULT_AGENT["ops"]]
        command = command_for({**DEFAULT_AGENT, "ops": parts}, "ops", ops.KEY, "p", "s", Choice("", ""))
        self.assertEqual(command[command.index("--allowedTools") + 1], "Read,Grep,Glob,Bash(T logs *)")
        denied = command[command.index("--disallowedTools") + 1]
        self.assertIn("Read(//c/environment-keys/**)", denied)
        self.assertIn("Edit,Write", denied)

    def test_a_person_starts_it_answers_in_the_same_session_and_can_stop_it(self):
        launcher = Launcher()
        ops.tend(self.state, False, launcher)
        self.assertEqual(launcher.done, [])
        ops.command(self.state, {"do": "start", "text": "slow pages"})
        ops.tend(self.state, True, launcher)
        ops.tend(self.state, False, launcher)
        self.assertEqual(launcher.done, [("start", "RECUR-ops")])
        ran = []

        def launch(command, key, cwd, timeout, started, env):
            ran.append(command)
            answer = (
                'The database is slow.\n```json\n[{"title": "Add an index", "plan": "Slow query.", "repo": "x"}]\n```'
            )
            return Outcome(0, json.dumps({"result": answer, "session_id": "abc-123"}))

        run = recurring_run.Recurring("ops", load_config(self.config), self.dir, str(self.config))
        with mock.patch.object(recurring_run, "launch", launch), redirect_stdout(StringIO()):
            self.assertTrue(run.step())
            self.assertFalse(run.step())
            ops.command(self.state, {"do": "say", "text": "since when?"})
            self.assertTrue(run.step())
        first, second = ran
        self.assertIn("slow pages", first[first.index("-p") + 1])
        self.assertIn(f"--config {self.config.resolve()} logs <environment>", first[first.index("-p") + 1])
        self.assertEqual(second[second.index("--resume") + 1], "abc-123")
        self.assertNotIn(SECRET, str(ran))
        talk = ops.read(self.state)
        self.assertEqual([one["who"] for one in talk["turns"]], ["You", "Agent", "You", "Agent"])
        self.assertEqual(talk["suggestions"][0], {"title": "Add an index", "plan": "Slow query.", "repo": ""})
        page = tab_environments.operations(Source(str(self.config), self.state, self.control, self.dir), 0)
        self.assertIn("The database is slow.", page)
        self.assertIn("Make Ticket", page)
        ops.command(self.state, {"do": "say", "text": "and now?"})
        with recurring.running_lock(self.state, ops.TASK):
            ops.command(self.state, {"do": "stop"})
            ops.tend(self.state, False, launcher)
        self.assertEqual(launcher.done[-1], ("stop", "RECUR-ops"))
        self.assertFalse(ops.waits(ops.read(self.state)))


if __name__ == "__main__":
    unittest.main()
