"""`python3 -m factory setup`, against services on this machine."""

import io
import os
import shutil
import subprocess
import tempfile
import threading
import tomllib
import unittest
from contextlib import redirect_stderr, redirect_stdout
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from unittest import mock

from factory import check, git_access, services, setup
from factory.config import load_config
from factory.local_server import LocalServer

TOKENS = {name: f"secret-{name.lower()}" for name in ("JIRA_TOKEN", "GITHUB_TOKEN", "GITLAB_TOKEN", "BITBUCKET_TOKEN")}
EVERYTHING = """
[supervisor]
max_agents = 3
max_tickets = 9
poll_minutes = 5
state_dir = "state/other"

[scope]
mode = "mine+unassigned"
user = "alex"
people = ["alex.gl"]
projects = ["PROJ"]
repos = ["portal"]
ignore = ["bot"]

[tickets]
kind = "jira"
url = "{url}"
text_fields = ["customfield_2"]

[code]
kind = "gitlab"
url = "{url}"
token_env = "GITLAB_TOKEN"
branch_only = ["billing"]

[code.projects]
portal = "web/portal"
billing = "partner/billing"

[limits]
by = "requests"
command = ["limits", "--json"]
every_minutes = 5.5

[limits.models]
"claude-opus-5-5" = "Opus 5.5"

[sandbox]
runtime = "podman"
network = "none"

[sandbox.repos.portal]
image = "registry.example.com/ci/python:3.12"
setup = "pip install -e '.[test]'"

[[monitor]]
repo = "portal"
name = "errors"
command = "test $(wc -l < log) -lt 5 && echo \\"ok\\""
confirm = 2

[[monitor]]
repo = "billing"
name = "jobs"
command = "true"

[launcher]
start = ["python3", "-B", "-m", "factory.local", "start", "{{key}}"]
stop = ["python3", "-B", "-m", "factory.local", "stop", "{{key}}"]

[agent]
first = ["claude", "{{prompt}}"]
resume = ["claude", "{{session}}"]
quiet_minutes = 3
wake_timeout_minutes = 60

[agent.models]
default = "claude-sonnet-5-5"
work = "claude-opus-5-5"
"""


class Answers(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"{}")

    def log_message(self, *args):
        pass


class SetupTest(unittest.TestCase):
    def setUp(self):
        server = LocalServer(("127.0.0.1", 0), Answers)
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.url = f"http://127.0.0.1:{server.server_port}"
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        self.path = self.dir / "factory.toml"
        portal = self.dir / "repos" / "portal"
        portal.mkdir(parents=True)
        subprocess.run(["git", "init", "-q", portal], check=True)
        subprocess.run(["git", "-C", portal, "remote", "add", "origin", "git@github.com:org/portal.git"], check=True)
        real = shutil.which
        no_git = mock.patch.object(git_access, "problems", return_value=[])
        no_git.start()
        self.addCleanup(no_git.stop)
        programs = {"claude": "/bin/claude", "tesseract": "/bin/tesseract", "gh": None, "glab": None}
        for patch in (
            mock.patch.object(setup, "ROOT", self.dir),
            mock.patch("shutil.which", lambda name, *a, **k: programs[name] if name in programs else real(name)),
            mock.patch.dict(os.environ, TOKENS),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def run_setup(self, *args, typed=None):
        """(exit code, what was printed, what was asked). `typed` answers in order; None means no terminal."""
        asked, lines = [], iter(typed or [])

        def ask(prompt):
            asked.append(prompt)
            line = next(lines)
            if isinstance(line, BaseException):
                raise line
            return line

        with redirect_stdout(io.StringIO()) as out, redirect_stderr(out):
            code = setup.main(["--config", str(self.path), *args], ask=ask, interactive=typed is not None)
        for token in TOKENS.values():
            self.assertNotIn(token, out.getvalue() + "".join(asked))
            if self.path.exists():
                self.assertNotIn(token, self.path.read_text())
        return code, out.getvalue(), asked

    def written(self):
        return tomllib.loads(self.path.read_text())

    def options(self, tickets, code):
        found = {"code": code, "code-url": self.url, "tickets": tickets, "user": "alex", "launcher": "local"}
        found["repos"] = "portal=org/portal"
        if tickets != code:
            found["tickets-url"] = self.url
        if tickets == "jira":
            found |= {"tickets-url": self.url, "projects": "PROJ"}
        elif tickets != code:
            found["issues"] = "org/tickets"
        return [part for name, value in found.items() for part in (f"--{name}", value)]

    def test_typed_answers_take_the_suggestions_and_write_only_what_differs(self):
        typed = ["", self.url, "", "", "alex", "", "", "", "", "", "claude-opus-5-6", "", "claude-haiku-5-5"]
        code, out, asked = self.run_setup(typed=typed)
        self.assertEqual((code, len(asked)), (0, len(typed)), out)
        self.assertIn("[github]", asked[0])
        self.assertIn("[portal=org/portal]", asked[5])
        written = self.written()
        self.assertEqual(sorted(written), ["agent", "code", "scope"])
        self.assertEqual(written["agent"], {"models": {"work": "claude-opus-5-6", "review": "claude-haiku-5-5"}})
        self.assertIn("Not that: an answer is needed.", out)
        self.assertEqual(written["scope"], {"user": "alex"})
        self.assertEqual(written["code"], {"kind": "github", "url": self.url, "projects": {"portal": "org/portal"}})
        cfg = load_config(self.path)
        self.assertEqual(cfg["scope"], {"user": "alex", "projects": ["portal"], "repos": ["portal"]})
        self.assertIn("GITHUB_TOKEN is set.", out)
        self.assertIn("The setup works.", out)

    def test_options_alone_set_up_every_pair_of_tools(self):
        for tickets in services.TICKETS:
            for code_kind in services.CODE:
                with self.subTest(tickets=tickets, code=code_kind):
                    self.path.unlink(missing_ok=True)
                    code, out, asked = self.run_setup(*self.options(tickets, code_kind))
                    self.assertEqual((code, asked), (0, []), out)
                    cfg = load_config(self.path)
                    self.assertEqual(services.tickets(cfg).name.lower(), tickets)
                    self.assertIs(type(services.code(cfg)), services.CODE[code_kind])

    def test_bitbucket_cloud_needs_no_address_and_keeps_the_bitbucket_token(self):
        options = self.options("jira", "bitbucket-cloud")
        at = options.index("--code-url")
        with mock.patch("factory.check.find", return_value=[]):
            code, out, _ = self.run_setup(*options[:at], *options[at + 2 :])
        self.assertEqual(code, 0, out)
        cfg = load_config(self.path)
        self.assertEqual(cfg["code"], {"kind": "bitbucket-cloud", "projects": {"portal": "org/portal"}})
        self.assertEqual(services.code(cfg).api.url, "https://api.bitbucket.org/2.0")
        self.assertEqual(services.token_names(cfg), {"JIRA_TOKEN", "BITBUCKET_TOKEN"})

    def test_without_a_terminal_a_missing_answer_names_its_option_and_no_guess_is_taken(self):
        for given, missing in (
            ([], "--code"),
            (["--code", "github"], "--user"),
            (["--code", "github", "--user", "alex"], "--repos"),
            (["--code", "gitlab"], "--code-url"),
            (["--code", "bitbucket", "--code-url", self.url], "--tickets"),
        ):
            with self.subTest(missing=missing):
                code, out, _ = self.run_setup(*given)
                self.assertEqual(code, 1)
                self.assertIn(f"{missing} is needed", out)
                self.assertFalse(self.path.exists())

    def test_the_settings_that_named_a_tickets_repos_are_left_out(self):
        old = EVERYTHING.format(url=self.url).replace('kind = "jira"', 'kind = "jira"\nrepo_field = "customfield_1"')
        self.path.write_text(old)
        code, out, _ = self.run_setup(typed=["y", *[""] * 16])
        self.assertEqual((code, "repo_field" in self.written()["tickets"]), (0, False), out)

    def test_an_option_that_does_not_apply_is_refused(self):
        code, out, _ = self.run_setup(*self.options("github", "github"), "--projects", "PROJ")
        self.assertEqual(code, 1)
        self.assertIn("--projects can't be used", out)
        self.assertFalse(self.path.exists())

    def test_an_address_with_a_token_in_it_is_refused_and_not_repeated(self):
        for address in (
            "https://oauth2:hunter2@gitlab.example.com",
            "https://gitlab.example.com?private_token=hunter2",
        ):
            with self.subTest(address=address):
                code, out, _ = self.run_setup("--code", "gitlab", "--code-url", address)
                self.assertEqual(code, 1)
                self.assertIn("--code-url: leave out", out)
                self.assertNotIn("hunter2", out)
                self.assertFalse(self.path.exists())

    def test_stopping_half_way_writes_nothing(self):
        for stop in (KeyboardInterrupt(), EOFError()):
            code, out, _ = self.run_setup(typed=["", self.url, "", "", stop])
            self.assertEqual(code, 1)
            self.assertIn("Nothing was written", out)
            self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["repos"])
        before = EVERYTHING.format(url=self.url)
        self.path.write_text(before)
        self.run_setup(typed=["y", "", "", KeyboardInterrupt()])
        self.assertEqual(self.path.read_text(), before)
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["factory.toml", "repos"])

    def test_a_file_that_is_there_changes_only_with_a_yes(self):
        before = EVERYTHING.format(url=self.url)
        self.path.write_text(before)
        code, out, _ = self.run_setup("--max-agents", "2")
        self.assertEqual(code, 1)
        self.assertIn("--replace", out)
        self.assertEqual(self.run_setup(typed=[""])[0], 1)
        self.assertEqual((self.path.read_text(), list(self.dir.glob("*.bak*"))), (before, []))

    def test_replacing_keeps_every_setting_and_a_copy_of_the_file(self):
        before = EVERYTHING.format(url=self.url)
        old = tomllib.loads(before)
        self.path.write_text(before)
        code, out, _ = self.run_setup("--replace", "--max-agents", "2")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.written(), {**old, "supervisor": {**old["supervisor"], "max_agents": 2}})
        self.assertEqual((self.dir / "factory.toml.bak").read_text(), before)
        self.assertNotIn("Left out", out)

        self.path.write_text(before)
        code, out, asked = self.run_setup(typed=["y", *[""] * 16])
        self.assertEqual(code, 0, out)
        self.assertEqual(self.written(), old)
        self.assertTrue(any("[claude-opus-5-5]" in prompt for prompt in asked), asked)
        self.assertEqual((self.dir / "factory.toml.bak2").read_text(), before)

    def test_none_clears_an_optional_setting_and_a_new_tool_drops_only_the_old_ones_own(self):
        self.path.write_text(EVERYTHING.format(url=self.url))
        options = ["--replace", "--code", "github", "--code-url", self.url, "--repos", "portal=org/portal"]
        code, out, _ = self.run_setup(*options, "--branch-only", "none", "--tickets-url", self.url)
        self.assertEqual(code, 0, out)
        written = self.written()
        self.assertEqual(written["code"], {"kind": "github", "url": self.url, "projects": {"portal": "org/portal"}})
        self.assertEqual(written["tickets"]["text_fields"], ["customfield_2"])
        self.assertEqual([one["name"] for one in written["monitor"]], ["errors", "jobs"])
        self.assertIn("[code] token_env", out)

    def test_a_new_tool_keeps_the_keys_that_still_fit_and_names_each_other_one(self):
        before = EVERYTHING.format(url=self.url)
        before = before.replace('token_env = "GITLAB_TOKEN"', 'token_env = "WORK_TOKEN"')
        before = before.replace('kind = "jira"', 'kind = "jira"\ntoken_env = "TICKETS_TOKEN"')
        self.path.write_text(before)
        options = ["--replace", "--code", "github", "--code-url", self.url, "--repos", "portal=org/portal"]
        options += ["--branch-only", "none", "--tickets", "github", "--issues", "org/tickets"]
        with mock.patch.dict(os.environ, {"WORK_TOKEN": "w", "TICKETS_TOKEN": "t"}):
            code, out, _ = self.run_setup(*options)
        self.assertEqual(code, 0, out)
        written = self.written()
        self.assertEqual(written["code"]["token_env"], "WORK_TOKEN")
        self.assertEqual(written["tickets"], {"token_env": "TICKETS_TOKEN", "issues": "org/tickets"})
        gone = out.split("your answers replace them: ")[1].split(". The copy")[0].split(", ")
        for name in ("[tickets] url", "[tickets] text_fields", "[code] branch_only"):
            self.assertIn(name, gone)
        self.assertIn("[code.projects] billing", gone)
        self.assertIn("[code.projects] portal", gone)
        self.assertNotIn("[tickets] token_env", gone)
        self.assertNotIn("[code] token_env", gone)
        self.assertIn("[scope] projects", gone)
        self.assertIn("Kept [code] token_env: what WORK_TOKEN holds is now sent to github.", out)
        self.assertIn("Kept [tickets] token_env: what TICKETS_TOKEN holds is now sent to github.", out)

    def test_a_new_tool_drops_a_token_named_for_another(self):
        for name, kept in (("GITLAB_TOKEN", False), ("GL_TOKEN", False), ("MY_GITHUB_TOKEN", True)):
            old = {
                "code": {"kind": "gitlab", "url": self.url},
                "tickets": {"token_env": name},
            }
            answers = ["--code", "github", "--code-url", self.url, "--repos", "portal=org/portal", "--user", "alex"]
            self.path.write_text(setup.toml(old))
            with self.subTest(name), mock.patch.dict(os.environ, {"MY_GITHUB_TOKEN": "m"}):
                code, out, _ = self.run_setup("--replace", *answers, "--launcher", "local", "--issues", "org/tickets")
                self.assertEqual(code, 0, out)
                self.assertEqual(self.written()["tickets"].get("token_env"), name if kept else None)
                named = any(line.startswith("Left out") and "[tickets] token_env" in line for line in out.splitlines())
                self.assertEqual(named, not kept)

    def test_a_new_code_tool_alone_names_the_scope_values_it_replaces(self):
        self.path.write_text(EVERYTHING.format(url=self.url))
        options = ["--replace", "--code", "github", "--code-url", self.url, "--repos", "portal=org/portal"]
        code, out, _ = self.run_setup(*options, "--branch-only", "none", "--projects", "OTHER")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.written()["tickets"]["text_fields"], ["customfield_2"])
        self.assertTrue(
            any(line.startswith("Left out") and "[scope] projects" in line for line in out.splitlines()), out
        )

    def test_the_old_tracker_section_is_left_out_and_said_to_be(self):
        self.path.write_text('[tracker]\nkind = "gitlab"\n')
        code, out, _ = self.run_setup("--replace", *self.options("github", "github"))
        self.assertEqual(code, 0, out)
        self.assertNotIn("tracker", self.written())
        self.assertIn("Left out [tracker]", out)
        self.assertNotIn("your answers replace them", out)

    def test_the_kits_example_files_are_never_written(self):
        for example in check.EXAMPLE.parent.glob("*.example.toml"):
            with self.subTest(example.name):
                before = example.read_text()
                self.path = example
                code, out, _ = self.run_setup("--replace", *self.options("github", "github"))
                self.assertEqual(code, 1)
                self.assertIn("kit's own example", out)
                self.assertEqual(example.read_text(), before)

    def test_a_file_that_cannot_be_read_stays(self):
        self.path.write_text("[scope\n")
        code, out, _ = self.run_setup("--replace")
        self.assertEqual(code, 1)
        self.assertIn("stays as it is", out)
        self.assertEqual(self.path.read_text(), "[scope\n")


if __name__ == "__main__":
    unittest.main()
