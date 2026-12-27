"""From no settings file at all to a working setup, and what holds until then."""

import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import tomllib
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from factory import check, git_access, loop, needed, ready, setup, supervisor
from factory.board_input import parse
from factory.config import DEFAULT_AGENT, DEFAULTS, LAUNCHERS, load_config, with_standards
from factory.local import Local, main
from factory.shared import Action
from factory.store import read_halt, read_health, write_record
from tests.test_setup import EVERYTHING
from tests.test_trackers import FakeService

OLD_EXAMPLE = r"""
[supervisor]
state_dir = "state/supervisor"
control_dir = "~/.config/software-factory"
max_agents = 1
max_per_model = 0
max_tickets = 5
lease_minutes = 15
max_restarts = 3
max_failures = 5
look_seconds = 10
idle_look_seconds = 60
poll_minutes = 2
conflict_minutes = 2
claim = "pick"

[scope]
mode = "mine+unassigned"
user = "<your username in the tracker>"
people = ["<other usernames whose comments may approve, such as your GitLab one>"]
projects = ["<PROJ>"]
ignore = ["<bots whose comments should wake nobody>"]
repos = ["<repo dir under repos/>"]

[tickets]
kind = "file"
path = "state/sim/tracker.json"

[code]
branch_only = []

[limits]
by = "auto"
command = []

[limits.models]
"<model ID, as in agent.models>" = "<name to show, such as Opus 5.5>"

[launcher]
start = ["systemctl", "--user", "enable", "--now", "factory-agent@{key}.service"]
stop = ["systemctl", "--user", "disable", "--now", "factory-agent@{key}.service"]
restart = ["systemctl", "--user", "restart", "factory-agent@{key}.service"]

[agent]
first = [
  "claude", "-p", "{prompt}", "--output-format", "json", "--session-id", "{session}", "--permission-mode", "dontAsk",
  "--allowedTools", "Read,Edit,Write,Grep,Glob,Skill,Bash",
  "--disallowedTools", "Agent,Task,Bash(glab mr merge *),Bash(glab mr approve *),Bash(gh pr merge *)",
]
resume = [
  "claude", "--resume", "{session}", "-p", "{prompt}", "--output-format", "json", "--permission-mode", "dontAsk",
  "--allowedTools", "Read,Edit,Write,Grep,Glob,Skill,Bash",
  "--disallowedTools", "Agent,Task,Bash(glab mr merge *),Bash(glab mr approve *),Bash(gh pr merge *)",
]
sleep_seconds = 5
wake_timeout_minutes = 480
checkpoint_seconds = 90
max_auto_wakes = 10
max_reviews = 2
quiet_minutes = 10
max_hold_minutes = 240

[agent.models]
work = "<the model that builds, and answers what comes back>"
review = "<the model that reviews: any one, large or small>"
"""

OLD_TRACKERS = r"""
[tickets]
kind = "jira"
url = "https://jira.example.com"
token_env = "JIRA_TOKEN"
text_fields = ["customfield_10200"]

[code]
kind = "gitlab"
url = "https://gitlab.example.com"
token_env = "GITLAB_TOKEN"
branch_only = ["billing"]

[code.projects]
portal = "web/portal"
billing = "partner/billing"

[code.targets]
portal = "develop"

[sandbox]
runtime = "podman"
network = "none"

[sandbox.repos.portal]
image = "registry.example.com/ci/python:3.12"
setup = "pip install -e '.[test]'"
build_network = "bridge"

[[monitor]]
repo = "portal"
name = "portal-errors"
command = "test $(journalctl -u portal --since -10min -p err -q | wc -l) -lt 5"
confirm = 2
"""

OLD_BITBUCKET = r"""
[tickets]
kind = "jira"
url = "https://jira.example.com"
token_env = "JIRA_TOKEN"

[code]
kind = "bitbucket-cloud"
token_env = "BITBUCKET_TOKEN"

[code.projects]
portal = "my-workspace/portal"

[scope]
user = "<your Jira username>"
people = ["<your Bitbucket account's uuid, with its braces, such as {504c3b62-8120-4f0c-a7bc-87800b9d6f70}>"]
"""

OLD_EXAMPLES = {
    "factory.example.toml": OLD_EXAMPLE,
    "factory.trackers.example.toml": OLD_TRACKERS,
    "factory.bitbucket-cloud.example.toml": OLD_BITBUCKET,
}


def effective(cfg):
    """What the factory goes by, with the standard of everything that is left out."""
    cfg = with_standards(cfg)
    cfg["agent"] = {**DEFAULT_AGENT, **cfg.get("agent", {})}
    cfg["scope"] = {"mode": "mine+unassigned", **cfg.get("scope", {})}
    cfg["code"] = {"branch_only": [], **cfg.get("code", {})}
    cfg["limits"] = {"by": "auto", "command": [], **cfg.get("limits", {})}
    for section in ("tickets", "code"):
        if (kind := cfg.get(section, {}).get("kind")) in setup.TOKENS:
            cfg[section] = {"token_env": setup.TOKENS[kind], **cfg[section]}
    return cfg


def loaded(text):
    with tempfile.TemporaryDirectory() as folder:
        config = Path(folder) / "factory.toml"
        config.write_text(text)
        return effective(load_config(config))


def without_optional_placeholders(cfg):
    """What the short example leaves out: nobody has to fill these in. Each is asserted to be a placeholder."""
    gone = (("scope", "people"), ("scope", "ignore"), ("limits", "models"), ("agent", "models"))
    for section, key in gone:
        value = cfg[section].pop(key)
        if not all(one.startswith("<") for one in (value.values() if isinstance(value, dict) else value)):
            raise AssertionError(f"[{section}] {key} held more than placeholders: {value}")
    cfg["agent"]["models"] = {}
    return cfg


class ExampleTest(unittest.TestCase):
    def test_each_example_loads_as_it_did(self):
        self.assertEqual(
            sorted(OLD_EXAMPLES), sorted(path.name for path in check.EXAMPLE.parent.glob("*.example.toml"))
        )
        for name, before in OLD_EXAMPLES.items():
            with self.subTest(name):
                old = loaded(before)
                if name == check.EXAMPLE.name:
                    old = without_optional_placeholders(old)
                self.assertEqual(loaded((check.EXAMPLE.parent / name).read_text()), old)

    def test_a_file_without_commands_gets_the_local_launcher_and_an_agent_that_may_not_ask(self):
        cfg = effective({})
        self.assertEqual(cfg["launcher"], LAUNCHERS["local"])
        self.assertIn("dontAsk", cfg["agent"]["first"])
        self.assertIn("dontAsk", cfg["agent"]["resume"])

    def test_what_a_file_gives_stays(self):
        given = {"launcher": {"start": ["a"], "stop": ["b"]}, "scope": {"repos": ["x"], "projects": ["Y"]}}
        cfg = with_standards({**given, "code": {"kind": "github", "projects": {"z": "o/z"}}})
        self.assertEqual((cfg["launcher"], cfg["scope"]), (given["launcher"], given["scope"]))


class LoadTest(unittest.TestCase):
    def test_a_file_with_the_code_tool_user_and_repos_is_like_a_full_one(self):
        small = {"code": {"kind": "github", "projects": {"portal": "org/portal"}}, "scope": {"user": "me"}}
        full = {
            "supervisor": DEFAULTS,
            "scope": {"mode": "mine+unassigned", "user": "me", "repos": ["portal"], "projects": ["portal"]},
            "code": small["code"],
            "launcher": LAUNCHERS["local"],
            "agent": DEFAULT_AGENT,
        }
        self.assertEqual(effective(small), effective(full))
        self.assertEqual(needed.missing(with_standards(small)), [])

    def test_the_full_file_of_the_setup_tests_keeps_every_value(self):
        given = tomllib.loads(EVERYTHING.format(url="https://tools.example"))
        with tempfile.TemporaryDirectory() as folder:
            config = Path(folder) / "factory.toml"
            config.write_text(EVERYTHING.format(url="https://tools.example"))
            loaded = load_config(config)
        for section, table in given.items():
            if isinstance(table, dict):
                self.assertEqual({key: loaded[section][key] for key in table}, table, section)
            else:
                self.assertEqual(loaded[section], table, section)


class FirstRunTest(unittest.TestCase):
    """A stand-in GitHub for the tickets and the code, and a bare repository that git can really push to."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        self.config = self.dir / "factory.toml"
        self.github = FakeService(
            {
                ("GET", "/user"): lambda m, q, b: {"login": "me"},
                ("GET", "/users/me"): lambda m, q, b: {"login": "me"},
                ("GET", "/repos/org/portal"): lambda m, q, b: {"full_name": "org/portal"},
            },
            "Authorization",
        )
        self.addCleanup(self.github.close)
        bare, clone = self.dir / "portal.git", self.dir / "repos" / "portal"
        for command in (
            ["init", "-q", "--bare", bare],
            ["init", "-q", clone],
            ["-C", clone, "-c", "user.name=a", "-c", "user.email=a@b", "commit", "-q", "--allow-empty", "-m", "a"],
            ["-C", clone, "remote", "add", "origin", bare],
        ):
            subprocess.run(["git", *map(str, command)], check=True, capture_output=True)
        real = shutil.which
        programs = {"claude": "/bin/claude", "tesseract": "/bin/tesseract", "gh": None, "glab": None}
        real_problems = git_access.problems
        for patch in (
            mock.patch.object(setup, "ROOT", self.dir),
            mock.patch.object(setup, "ENV_FILE", str(self.dir / "env")),
            mock.patch.object(git_access, "problems", lambda cfg, names=None: real_problems(cfg, names, self.dir)),
            mock.patch("shutil.which", lambda name, *a, **k: programs[name] if name in programs else real(name)),
            mock.patch.object(check, "_guard", lambda: iter(())),
            mock.patch.object(check, "_hooks_off", lambda: iter(())),
            mock.patch.dict(os.environ, {"GITHUB_TOKEN": "secret-token"}),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        os.environ.pop("FACTORY_RUN", None)

    def run_line(self, line):
        with redirect_stdout(io.StringIO()) as out:
            supervisor.main(["--config", str(self.config), *parse(line)])
        return out.getvalue()

    def save(self, name, value):
        return self.run_line(f"settings {json.dumps({name: value})}")

    def test_one_command_writes_a_small_file_and_opens_the_board_on_settings(self):
        with (
            mock.patch.object(Local, "up", return_value="http://board/#settings") as up,
            redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(main(["--config", str(self.config)]), 0)
        up.assert_called_once_with("settings")
        self.assertEqual(load_config(self.config)["supervisor"]["claim"], "pick")
        self.assertNotIn("secret-token", self.config.read_text())

    def test_settings_alone_lead_to_a_working_setup(self):
        self.config.write_text("")
        missing = [one["setting"] for one in needed.missing(load_config(self.config))]
        self.assertEqual(missing, ["code.kind", "scope.user", "scope.repos"])
        with self.assertRaisesRegex(SystemExit, "Nothing starts yet"):
            self.run_line("claim portal-1")
        with self.assertRaises(loop.NotReady):
            loop.load_when_ready(str(self.config))

        self.save("code.kind", "github")
        self.save("code.url", self.github.url)
        self.save("scope.user", "me")
        self.save("scope.repos", "org/portal")

        cfg = load_config(self.config)
        self.assertEqual(cfg["code"]["projects"], {"portal": "org/portal"})
        self.assertEqual(cfg["scope"], {"user": "me", "repos": ["portal"], "projects": ["portal"]})
        self.assertEqual(ready.unmet(cfg), [])
        self.assertEqual([one["text"] for one in check.find(self.config)], [])
        self.assertNotIn("secret-token", self.config.read_text())

    def test_a_setting_that_is_there_and_wrong_still_holds_everything(self):
        self.config.write_text(
            f'[code]\nkind = "github"\nurl = "{self.github.url}"\n[code.projects]\nportal = "org/portal"\n'
            '[scope]\nuser = "nobody-there"\n'
        )
        self.assertEqual([one["setting"] for one in ready.unmet(load_config(self.config))], ["scope.user"])

    def test_git_that_may_not_push_holds_everything_and_says_how_to_sign_in(self):
        self.config.write_text(
            f'[code]\nkind = "github"\nurl = "{self.github.url}"\n[code.projects]\nportal = "org/portal"\n'
            '[scope]\nuser = "me"\n'
        )
        clone = self.dir / "repos" / "portal"
        subprocess.run(
            ["git", "-C", clone, "remote", "set-url", "origin", "https://github.com/org/portal.git"], check=True
        )
        said = "fatal: could not read Username for 'https://github.com': terminal prompts disabled"
        with mock.patch.object(git_access, "_git", lambda *args: (False, said) if "push" in args else (True, "")):
            [one] = ready.unmet(load_config(self.config))
        self.assertEqual(one["text"], "git can't push to repo org/portal")
        self.assertIn("Sign git in", one["fix"])

    def test_an_empty_file_marks_what_is_needed_and_nothing_else(self):
        self.config.write_text("")
        untouched = dict.fromkeys(("code.kind", "code.url", "scope.user", "scope.projects"), "")
        found = json.loads(self.run_line(f"settings-check {json.dumps(untouched)}"))
        self.assertEqual(
            {name: one["state"] for name, one in found.items()},
            {"code.kind": "bad", "code.url": "good", "scope.user": "bad", "scope.projects": "good"},
        )

    def test_halt_works_when_the_settings_do_not(self):
        self.config.write_text(f'[supervisor]\nstate_dir = "{self.dir}/state"\n')
        with redirect_stdout(io.StringIO()):
            self.assertEqual(supervisor.main(["--config", str(self.config), "halt"]), 0)
        self.assertTrue(read_halt(load_config(self.config)["supervisor"]["control_dir"]).all)

    def test_a_setting_that_turns_wrong_holds_starts_and_nothing_else(self):
        good = (
            f'[supervisor]\nstate_dir = "{self.dir}/state"\n[code]\nkind = "github"\nurl = "{self.github.url}"\n'
            '[code.projects]\nportal = "org/portal"\n[scope]\nuser = "me"\n'
        )
        self.config.write_text(good)
        running = loop.Loop(str(self.config))
        now = time.time()
        running._reload(now)
        self.assertEqual(running.sv.held, "")

        self.config.write_text(good.replace('"me"', '"nobody-there"'))
        running._reload(now + 1)
        sv = running.sv
        self.assertIn("Nothing starts yet", sv.held)
        with self.assertRaisesRegex(SystemExit, "Nothing starts yet"):
            sv.claim("portal-1")
        write_record(sv.state, "portal-1", {"key": "portal-1", "repos": ["portal"]})
        planned = [Action("restart", "portal-1", ""), Action("flag", "portal-1", "")]
        with mock.patch.object(sv, "_plan_one", return_value=planned):
            self.assertEqual([a.kind for a in sv.plan(now)], ["flag", "skip"])

        sv.held = "held"
        with mock.patch.object(sv.tracker, "ready", return_value=[]), mock.patch.object(sv, "poll", return_value=[]):
            sv.reconcile()
        self.assertEqual([p["text"] for p in read_health(sv.state)["problems"] if p["text"] == "held"], ["held"])

    def test_halt_works_when_the_file_cannot_be_read(self):
        self.config.write_text("[supervisor\n")
        usual, systemd = self.dir / "usual", self.dir / "systemd"
        with (
            mock.patch.dict(DEFAULTS, {"state_dir": str(usual)}),
            mock.patch.object(supervisor, "SYSTEMD_CONTROL", str(systemd)),
            redirect_stdout(io.StringIO()) as out,
        ):
            self.assertEqual(supervisor.main(["--config", str(self.config), "halt"]), 0)
        self.assertEqual([read_halt(usual).all, read_halt(systemd).all], [True, True])
        self.assertIn(
            f"goes in {usual} and {systemd}. A folder set elsewhere in that file is not halted.", out.getvalue()
        )

    def test_the_address_check_sends_no_token(self):
        self.config.write_text("")
        seen = []
        with mock.patch("urllib.request.urlopen", lambda request, timeout: seen.append(dict(request.header_items()))):
            self.run_line(f'settings-check {json.dumps({"code.url": "https://typed.example"})}')
        self.assertEqual([sorted(headers) for headers in seen], [["User-agent"]])

    def test_another_tool_drops_the_old_address_and_token_name(self):
        self.config.write_text(
            '[code]\nkind = "gitlab"\nurl = "https://gitlab.example.com"\ntoken_env = "GITLAB_TOKEN"\n'
        )
        self.save("code.kind", "github")
        self.assertEqual(tomllib.loads(self.config.read_text())["code"], {"kind": "github"})

    def test_an_address_with_a_password_is_refused_and_not_repeated(self):
        self.config.write_text("")
        with self.assertRaises(SystemExit) as refused:
            self.save("code.url", "https://me:hunter2@gitlab.example.com")
        self.assertFalse(re.search("hunter2", str(refused.exception) + self.config.read_text()))


if __name__ == "__main__":
    unittest.main()
