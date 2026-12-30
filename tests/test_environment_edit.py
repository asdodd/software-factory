"""Changing the environments in factory.toml from Environment Settings, against `sim_aws` and a small web server."""

import json
import os
import sys
import tempfile
import threading
import tomllib
import unittest
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from unittest import mock

from factory import board_input, environment_edit, environments, tab_environment_settings, tab_environments
from factory.board_tab import Source
from factory.local_server import LocalServer

KIT = Path(__file__).parent.parent
SIM = [sys.executable, "-B", str(KIT / "factory" / "sim_aws.py")]
FAKE = """import json, sys
words = sys.argv[1:]
there = "eu-west-1" not in words and "Name=tag:Name,Values=web" in words
machine = {"InstanceId": "i-1", "State": {"Name": "running"}, "Tags": []}
print(json.dumps({
    "Stacks": [{"StackName": "portal", "StackId": "1", "StackStatus": "CREATE_COMPLETE"}],
    "Reservations": [{"Instances": [machine]}] if there else [],
}))
"""


class Page(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"all well")

    def log_message(self, *args):
        pass


class EditTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.config = Path(folder.name) / "factory.toml"
        self.config.write_text("")
        mock.patch.dict(os.environ, {"FACTORY_RUN": ""}).start()
        self.addCleanup(mock.patch.stopall)
        server = LocalServer(("127.0.0.1", 0), Page)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.url = f"http://127.0.0.1:{server.server_port}/"

    def do(self, **wanted):
        return environment_edit.command(str(self.config), json.dumps(wanted))

    def try_(self, **wanted):
        return json.loads(environment_edit.check(str(self.config), json.dumps(wanted)))

    def web(self, check=None, env=0, was="Test", **values):
        return {"do": "check", "env": env, "was": was, "check": check, "kind": "web", "values": values}

    def cfg(self):
        return tomllib.loads(self.config.read_text())["environments"]["list"]

    def sim(self, **values):
        defaults = f"{{ aws = {json.dumps(SIM)} }}"
        self.config.write_text(f'[[environments.list]]\nname = "Test"\ndefaults = {defaults}\n')
        return {"do": "check", "env": 0, "was": "Test", "check": None, "kind": "aws-instances", "values": values}

    def test_from_an_empty_file_to_a_result_on_the_monitoring_page(self):
        self.do(do="add", name="Test")
        self.do(**self.web(url=self.url, name="Portal answers"))
        state = self.config.parent / "state"
        self.config.write_text(f'[supervisor]\nstate_dir = "{state}"\n\n' + self.config.read_text())
        environments.look(str(self.config))
        page = tab_environments.view(Source(str(self.config), state, state, state), environments.latest(state)["at"])
        self.assertIn("Portal answers", page)
        self.assertNotIn("Sample Data", page)

    def test_the_rest_of_the_file_and_its_comments_stay(self):
        before = (
            '# mine\n[supervisor]\nmax_agents = 2  # few\n\n# the test one\n[[environments.list]]\nname = "Test"  # t\n'
            '\n[[environments.list.checks]]\n# why this\nkind = "web"\nurl = "http://a.example"  # old\n'
            '\n# the next\n[[environments.list]]\nname = "Ops"\n\n[code]\ntool = "github"\n'
        )
        self.config.write_text(before)
        self.do(**self.web(check=0, url=self.url))
        self.assertEqual(self.config.read_text(), before.replace('"http://a.example"  # old', f'"{self.url}"  # old'))
        self.do(do="rename", env=0, was="Test", name="Staging")
        self.assertIn('name = "Staging"  # t', self.config.read_text())
        self.do(do="remove", env=0, was="Staging")
        left = self.config.read_text()
        for kept in ("# mine", "max_agents = 2  # few", "# the test one", "# the next", 'tool = "github"'):
            self.assertIn(kept, left)
        self.assertEqual([one["name"] for one in self.cfg()], ["Ops"])

    def test_shared_values_and_a_check_removed(self):
        self.do(do="add", name="Test")
        self.do(**self.web(url=self.url))
        self.do(do="shared", env=0, was="Test", values={"region": "eu-west-1", "profile": "ro"})
        self.assertEqual(self.cfg()[0]["defaults"], {"region": "eu-west-1", "profile": "ro"})
        self.do(do="shared", env=0, was="Test", values={"profile": ""})
        self.assertEqual(self.cfg()[0]["defaults"], {"region": "eu-west-1"})
        self.do(do="drop", env=0, was="Test", check=0)
        self.assertNotIn("checks", self.cfg()[0])

    def shared(self, *tags):
        """An environment whose instances are all gone in eu-west-1, with a check of its stacks beside them."""
        fake = self.config.parent / "aws.py"
        fake.write_text(FAKE)
        checks = "".join(
            f'[[environments.list.checks]]\nkind = "aws-instances"\nname = "Machines"\ntags = {{ Name = "{tag}" }}\n'
            for tag in tags
        )
        self.config.write_text(
            f'[[environments.list]]\nname = "Test"\ndefaults = {{ aws = {json.dumps([sys.executable, str(fake)])} }}\n'
            f'[[environments.list.checks]]\nkind = "aws-stacks"\nname = "Stacks"\n{checks}'
        )
        return {"do": "shared", "env": 0, "was": "Test", "values": {"region": "eu-west-1"}}

    def test_a_shared_value_that_breaks_one_check_is_not_saved(self):
        wanted = self.shared("web")
        before = self.config.read_text()
        said = self.try_(**wanted)
        self.assertEqual(said, {"state": "bad", "why": "Machines: no instance matches its settings"})
        with self.assertRaisesRegex(SystemExit, "Machines: no instance"):
            self.do(**wanted)
        self.assertEqual(self.config.read_text(), before)

    def test_a_check_that_was_broken_already_does_not_block_a_shared_value(self):
        self.do(**self.shared("nowhere"))
        self.assertEqual(self.cfg()[0]["defaults"]["region"], "eu-west-1")

    def test_an_address_that_does_not_answer_is_marked_and_not_saved(self):
        self.do(do="add", name="Test")
        before = self.config.read_text()
        said = self.try_(**self.web(url="http://127.0.0.1:9/"))
        self.assertEqual(said["state"], "bad")
        self.assertIn("No answer", said["why"])
        with self.assertRaisesRegex(SystemExit, "No answer"):
            self.do(**self.web(url="http://127.0.0.1:9/"))
        self.assertEqual(self.config.read_text(), before)

    def test_an_ec2_filter_that_finds_nothing_is_marked(self):
        self.assertEqual(self.try_(**self.sim(tags="Name=portal-*"))["state"], "good")
        said = self.try_(**self.sim(tags="Name=nowhere"))
        self.assertEqual(said, {"state": "bad", "why": "no instance matches its settings"})

    def test_without_the_aws_program_it_says_so_and_can_be_saved(self):
        self.config.write_text('[[environments.list]]\nname = "Test"\n')
        wanted = {"do": "check", "env": 0, "was": "Test", "check": None, "kind": "aws-alarms", "values": {}}
        with mock.patch.dict(os.environ, {"PATH": str(self.config.parent)}):
            said = self.try_(**wanted)
            self.do(**wanted)
        self.assertEqual(said, {"state": "unsure", "why": "Can't check now: there is no aws program here"})

    def test_the_page_cannot_make_the_factory_run_or_read_anything(self):
        self.do(do="add", name="Test")
        before = self.config.read_text()
        check = {"do": "check", "env": 0, "was": "Test", "check": None}
        for wanted in (
            {**check, "kind": "command", "values": {"command": "rm"}},
            {**check, "kind": "aws-alarms", "values": {"aws": "rm"}},
            {**check, "kind": "aws-services", "values": {"cluster": "c", "services": "a,--endpoint-url=http://x"}},
            {**check, "kind": "aws-metric", "values": {"namespace": "file:///etc/passwd", "metric": "m"}},
            {"do": "shared", "env": 0, "was": "Test", "values": {"aws": "rm"}},
        ):
            with self.subTest(wanted), self.assertRaises(SystemExit):
                self.do(**wanted)
        self.assertEqual(self.config.read_text(), before)
        with mock.patch.dict(os.environ, {"FACTORY_RUN": "A-1"}), self.assertRaisesRegex(SystemExit, "only a person"):
            self.do(do="add", name="Other")

    def test_a_command_check_stays_as_the_file_has_it(self):
        self.config.write_text(
            '[[environments.list]]\nname = "Test"\n[[environments.list.checks]]\nkind = "command"\ncommand = "true"\n'
        )
        page = tab_environment_settings.view(Source(str(self.config), self.config, self.config, self.config), 0)
        self.assertIn("This page can't change it", page)
        self.assertNotIn('value="true"', page)
        with self.assertRaisesRegex(SystemExit, "factory.toml only"):
            self.do(do="check", env=0, was="Test", check=0, kind="command", values={"name": "x"})

    def test_a_file_that_changed_meanwhile_is_left_alone(self):
        self.do(do="add", name="Test")
        with self.assertRaisesRegex(SystemExit, "changed"):
            self.do(do="remove", env=0, was="Other")

    def test_the_board_takes_both_commands(self):
        for name in ("environments-set", "environments-check"):
            self.assertEqual(board_input.parse(f'{name} {{"do": "add"}}'), [name, '{"do": "add"}'])


if __name__ == "__main__":
    unittest.main()
