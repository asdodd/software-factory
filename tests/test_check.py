"""The setup check, against services that answer, refuse or are not there."""

import io
import json
import os
import shutil
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from unittest import mock

from factory import check, git_access
from factory.local_server import LocalServer
from factory.version import KIT
from tests.test_guard import can_withhold

SETTINGS = """
[scope]
user = "alex"
mode = "mine"
projects = ["PROJ"]
repos = ["portal"]
[launcher]
start = ["sh", "-c", "true"]
stop = ["sh", "-c", "true"]
[tickets]
kind = "jira"
url = "{jira}"
[code]
kind = "gitlab"
url = "{gitlab}"
[code.projects]
portal = "group/portal"
[agent]
first = ["sh"]
"""
ANSWERS = {
    "/rest/api/2/myself": 200,
    "/rest/api/2/project/PROJ": 200,
    "/api/v4/user": 200,
    "/api/v4/projects/group%2Fportal": 200,
}


def own_settings(test, root):
    """Keep this computer's own and managed settings out of a test: folders it can fill, in their place."""
    own, managed = root / "own", root / "managed"
    for folder in (own, managed):
        folder.mkdir()
    for patch in (
        mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(own)}),
        mock.patch.object(check, "MANAGED", managed),
    ):
        patch.start()
        test.addCleanup(patch.stop)
    return own, managed


class CheckTest(unittest.TestCase):
    def setUp(self):
        self.answers = answers = dict(ANSWERS)

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(answers.get(self.path, 404))
                self.end_headers()
                self.wfile.write(b'{"issueTypes": [{"id": "3", "name": "Task", "subtask": false}]}')

            def log_message(self, *args):
                pass

        self.server = LocalServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        no_git = mock.patch.object(git_access, "problems", return_value=[])
        no_git.start()
        self.addCleanup(no_git.stop)
        own_settings(self, Path(self.tmp.name))
        self.path = Path(self.tmp.name) / "factory.toml"
        self.path.write_text(SETTINGS.format(jira=self.url, gitlab=self.url))
        self.tesseract = "/bin/tesseract"
        real = shutil.which
        which = mock.patch("shutil.which", lambda name, *a, **k: self.tesseract if name == "tesseract" else real(name))
        which.start()
        self.addCleanup(which.stop)

    def find(self, **tokens):
        with mock.patch.dict(os.environ, {"JIRA_TOKEN": "one", "GITLAB_TOKEN": "two", **tokens}):
            return [(one["text"], one["fix"]) for one in check.find(self.path)]

    def test_a_setup_that_works_has_no_issues(self):
        self.assertEqual(self.find(), [])

    def test_tesseract_is_not_asked_for_while_there_is_no_image(self):
        self.tesseract = None
        self.assertEqual(self.find(), [])

    def test_a_missing_tesseract_only_warns_and_says_how_to_install_it(self):
        self.tesseract = None
        attached = Path(self.tmp.name) / "tickets" / "T-1" / "attachments"
        attached.mkdir(parents=True)
        (attached / "screen.PNG").write_bytes(b"png")
        with mock.patch.dict(os.environ, {"JIRA_TOKEN": "one", "GITLAB_TOKEN": "two"}):
            [found] = check.find(self.path)
            with mock.patch("sys.stdout", new_callable=io.StringIO) as out:
                self.assertEqual(check.main(["--config", str(self.path)]), 0)
        self.assertEqual((found["text"], found["stops"]), (check.NO_TESSERACT, []))
        self.assertRegex(found["fix"], "(brew|apt-get|dnf) install tesseract")
        self.assertIn("install tesseract", out.getvalue())

    def test_a_refused_token_is_one_issue_that_names_the_token(self):
        for status, text in (
            (401, "Jira refused the token"),
            (403, "Jira denied access"),
            (503, "Jira has a problem (HTTP 503)"),
        ):
            with self.subTest(status):
                self.answers["/rest/api/2/myself"] = status
                [(said, fix)] = self.find()
                self.assertEqual(said, text)
                self.assertIn("JIRA_TOKEN", fix)

    def test_a_repo_the_token_cannot_see_is_named(self):
        self.answers["/api/v4/projects/group%2Fportal"] = 404
        [(text, fix)] = self.find()
        self.assertEqual(text, "GitLab doesn't show repo group/portal")
        self.assertIn("the token can't see it", fix)

    def test_a_branch_only_repo_without_an_address_is_named(self):
        text = self.path.read_text()
        for named, expected in (
            ('["portal"]', []),
            ('["portal", "payroll"]', ["branch_only names a repo that isn't in [code.projects]: payroll"]),
            ('["group/"]', []),
            ('["group/", "web/x/"]', ["branch_only names a group with no repo in [code.projects]: web/x/"]),
            ('"portal"', ["The branch-only repos can't be read"]),
        ):
            with self.subTest(named):
                self.path.write_text(text.replace('kind = "gitlab"', f'kind = "gitlab"\nbranch_only = {named}'))
                self.assertEqual([said for said, _ in self.find()], expected)

    def test_a_target_branch_of_a_repo_without_an_address_is_named(self):
        text = self.path.read_text()
        for named, expected in (
            ('portal = "next"', []),
            ('payroll = "next"', ["[code.targets] names a repo that isn't in [code.projects]: payroll"]),
            ("portal = 1", ["The target branches can't be read"]),
        ):
            with self.subTest(named):
                self.path.write_text(f"{text}\n[code.targets]\n{named}\n")
                self.assertEqual([said for said, _ in self.find()], expected)

    def test_a_service_that_is_not_there_does_not_hide_the_other(self):
        self.path.write_text(SETTINGS.format(jira="http://127.0.0.1:1", gitlab=self.url))
        self.answers["/api/v4/user"] = 401
        self.assertEqual([text for text, _ in self.find()], ["Jira did not answer", "GitLab refused the token"])

    def test_each_issue_concerns_the_services_it_stops(self):
        text = self.path.read_text()
        for old, new, concerned in (
            ("", "", []),
            ('first = ["sh"]', 'first = ["not-installed"]', ["Agents"]),
            ('start = ["sh"', 'start = ["not-installed"', ["Agents"]),
            ('kind = "gitlab"', 'kind = "svn"', ["Code"]),
            ('kind = "jira"', 'kind = "jira"\ntext_fields = ["<field>"]', ["Jira"]),
            ("PROJ", "OTHER", ["Jira"]),
            ("group/portal", "group/other", ["GitLab"]),
            ("[agent]", '[agent.models]\nwork = "<model>"\n[agent]', ["Agents"]),
            ("[tickets]", "[tracker]", ["GitLab"]),
            ("[scope]", "[scope", ["Tickets", "Code", "Agents"]),
        ):
            with self.subTest(new):
                self.path.write_text(text.replace(old, new) if old else text)
                with mock.patch.dict(os.environ, {"JIRA_TOKEN": "one", "GITLAB_TOKEN": "two"}):
                    found = check.find(self.path)
                self.assertEqual(
                    [name for name in check.used(self.path) if any(name in one["stops"] for one in found)], concerned
                )
                self.assertLessEqual({name for one in found for name in one["stops"]}, set(check.used(self.path)))

    def test_one_tool_that_holds_both_is_checked_with_each_project_of_the_scope(self):
        self.answers.update({"/user": 200, "/repos/org/portal": 200})
        self.path.write_text(
            SETTINGS[: SETTINGS.index("[tickets]")]
            + f'[code]\nkind = "github"\nurl = "{self.url}"\n'
            '[code.projects]\nportal = "org/portal"\n[agent]\nfirst = ["sh"]\n'
        )
        self.assertEqual(check.used(self.path), ["GitHub", "Agents"])
        self.assertEqual(
            self.find(GITHUB_TOKEN="x"),
            [("No repo holds the tickets of project PROJ", "In [scope], projects can name: portal.")],
        )
        self.path.write_text(self.path.read_text().replace("PROJ", "portal"))
        self.assertEqual(self.find(GITHUB_TOKEN="x"), [])
        self.answers["/user"] = 401
        self.assertEqual([text for text, _ in self.find(GITHUB_TOKEN="x")], ["GitHub refused the token"])

    def test_a_token_never_shows_in_an_issue(self):
        found = self.find(JIRA_TOKEN="hush\nhush")
        self.assertEqual([text for text, _ in found], ["Jira's url or token can't be used"])
        self.assertNotIn("hush", str(found))

    def test_a_missing_token_and_unfilled_settings_are_named(self):
        self.path.write_text(SETTINGS.format(jira="<your Jira>", gitlab=self.url))
        with mock.patch.dict(os.environ, {"JIRA_TOKEN": "one"}):
            os.environ.pop("GITLAB_TOKEN", None)
            found = {one["text"]: one["fix"] for one in check.find(self.path)}
        self.assertIn("tickets.url", found["Some settings still hold a placeholder"])
        self.assertIn("GITLAB_TOKEN", found["GitLab's token is missing"])

    def test_the_example_and_a_missing_or_broken_file_are_issues(self):
        self.assertIn("example setup", check.find(check.EXAMPLE)[0]["text"])
        for text in ("[scope", None):
            self.path.write_text(text) if text else self.path.unlink()
            self.assertEqual([text for text, _ in self.find()], ["The settings can't be read"])

    def test_settings_with_missing_parts_are_an_issue_and_not_a_crash(self):
        for text, said in (
            ('[tickets]\nkind = "jira"\n[code]\nkind = "gitlab"', "The ticket tool's address isn't set"),
            ('[code]\nkind = "github"', "Code can't be read"),
            ('[tickets]\nkind = "file"', "Tickets can't be read"),
            ("tickets = 1\ncode = 1", "settings have the wrong shape"),
            ('[code]\nkind = "github"\nprojects = 1', "settings have the wrong shape"),
        ):
            with self.subTest(text):
                self.path.write_text(text)
                self.assertTrue(any(said in found for found, _ in self.find()), self.find())


class GuardTest(unittest.TestCase):
    """The real guard, in a copy of the kit that each test can break."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.kit = Path(tmp.name) / "kit"
        self.temp = Path(tmp.name) / "temp"
        self.temp.mkdir()
        self.own, self.managed = own_settings(self, Path(tmp.name))
        self.restore()
        self.settings = self.kit / ".claude" / "settings.json"
        self.settings.parent.mkdir()
        shutil.copy(KIT / ".claude" / self.settings.name, self.settings)
        for patch in (
            mock.patch.object(check, "KIT", self.kit),
            mock.patch.object(tempfile, "tempdir", None),
            mock.patch.dict(os.environ, {"TMPDIR": str(self.temp)}),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def restore(self):
        shutil.copytree(KIT / "hooks", self.kit / "hooks", dirs_exist_ok=True)

    def part(self, pattern):
        [path] = (self.kit / "hooks").glob(pattern)
        return path

    def found(self):
        issues = list(check._guard())
        self.assertEqual([one["stops"] for one in issues], [["Agents"]] * len(issues))
        self.assertEqual(list(self.temp.iterdir()), [])
        return [one["text"] for one in issues]

    def test_a_guard_that_works_has_no_issue_and_leaves_no_files(self):
        self.assertEqual(self.found(), [])

    def test_a_guard_the_settings_do_not_run_before_both_reads_is_missing(self):
        [entry] = json.loads(self.settings.read_text())["hooks"]["PreToolUse"]
        for hooks in ([], [{**entry, "matcher": "Read"}], [{**entry, "matcher": "Bash|Write"}]):
            with self.subTest(hooks):
                self.settings.write_text(json.dumps({"hooks": {"PreToolUse": hooks}}))
                self.assertEqual(self.found(), ["The guard isn't set up for agents"])
        for text in ("{", "[]"):
            with self.subTest(text):
                self.settings.write_text(text)
                self.assertEqual(self.found(), ["The guard isn't set up for agents"])
        self.settings.unlink()
        self.assertEqual(self.found(), ["The guard isn't set up for agents"])

    def test_a_guard_that_cannot_start(self):
        for text in ("import not_there\n", "def (\n"):
            with self.subTest(text):
                self.part("*-guard.py").write_text(text)
                self.assertEqual(self.found(), ["The guard can't start"])
        self.part("*-guard.py").unlink()
        self.assertEqual(self.found(), ["The guard can't start"])

    def test_a_guard_that_blocks_nothing(self):
        self.part("*-check.sh").write_text("echo CLEAR\n")
        self.assertEqual(self.found(), ["The guard lets marked files through"])
        self.restore()
        self.part("*-guard.py").write_text("")
        self.assertEqual(self.found(), ["The guard lets marked files through"])

    def test_a_guard_broken_only_for_shell_reads(self):
        path = self.part("*-guard.py")
        good = path.read_text()
        for body, said in (
            ("return []", "The guard lets marked files through"),
            ("raise ValueError", "The guard blocks every file"),
        ):
            with self.subTest(body):
                start = "def bash_targets(cmd, cwd):\n"
                self.assertIn(start, good)
                path.write_text(good.replace(start, f"{start}    {body}\n"))
                self.assertEqual(self.found(), [said])

    def test_a_guard_that_says_it_left_a_file_out_but_shows_it(self):
        path = self.part("*-guard.py")
        good, start = path.read_text(), "def wrapped(cmd, sandbox):\n"
        self.assertIn(start, good)
        path.write_text(good.replace(start, f"{start}    return 'true; ' + cmd\n"))
        self.assertEqual(self.found(), ["The guard lets marked files through"] if can_withhold() else [])

    def test_a_guard_that_blocks_everything(self):
        self.part("*-check.sh").write_text("echo 'UNCHECKED: a tool is missing'\n")
        self.assertEqual(self.found(), ["The guard blocks every file"])

    def test_each_kind_of_marking_that_gets_through_is_named(self):
        check_file = self.part("*-check.sh")
        good = check_file.read_text()
        self.stand_in_for_missing_tools()
        self.assertEqual(self.found(), [])
        for rule, instead, kind in (
            ("ppt/slideLayouts/*|", "", "a slide layout"),
            ("ppt/slideMasters/*|", "", "a slide master"),
            ("ppt/notesMasters/*|", "", "a notes master"),
            ("ppt/handoutMasters/*|", "", "a handout master"),
            ("word/header*|", "", "a document's header"),
            ("word/footer*|", "", "a document's footer"),
            ("docProps/*|", "", "document properties"),
            ("customXml/*|", "", "a document's custom data"),
            ("|styles.xml", "", "OpenDocument styles"),
            ("|meta.xml", "", "OpenDocument properties"),
            ("(odd|even|first)", "(none)", "a spreadsheet's print header"),
            ('echo "MARKING: email header"', "true", "an email's header"),
            ('echo "MARKING: email subject"', "true", "an Outlook email's subject"),
            ('echo "MARKING: PDF metadata"', "true", "PDF properties"),
            ("if(m) print", "if(0) print", "the top of a PDF's page"),
        ):
            with self.subTest(kind):
                self.assertEqual(good.count(rule), 1)
                check_file.write_text(good.replace(rule, instead))
                [found] = check._guard()
                self.assertEqual(found["text"], "The guard lets marked files through")
                self.assertIn(f"It missed a marking in: {kind}. ", found["fix"])

    def stand_in_for_missing_tools(self):
        """CI has no PDF or Outlook reader, so a plain one takes its place and the guard's rules still run."""
        tools = self.kit / "tools"
        tools.mkdir()
        for name, script in (
            ("pdfinfo", 'for file; do :; done\ngrep -a /Title "$file"'),
            ("pdftotext", "grep -ao '([^)]*) Tj' \"$2\" | sed 's/^(//; s/) Tj$//' > \"$3\""),
            ("markitdown", 'cat "$1"'),
        ):
            if not shutil.which(name):
                (tools / name).write_text(f"#!/bin/sh\n{script}\n")
                (tools / name).chmod(0o755)
        patch = mock.patch.dict(os.environ, {"PATH": f"{os.environ['PATH']}{os.pathsep}{tools}"})
        patch.start()
        self.addCleanup(patch.stop)

    def hooks(self):
        return [(one["text"], one["stops"]) for one in check._hooks_off()]

    def test_hooks_switched_off_in_any_settings_file_name_that_file(self):
        (self.managed / "managed-settings.d").mkdir()
        off = json.dumps({"disableAllHooks": True})
        kit_own = self.settings.read_text()
        for path in (
            self.settings,
            self.settings.with_name("settings.local.json"),
            self.own / "settings.json",
            self.managed / "managed-settings.json",
            self.managed / "managed-settings.d" / "10-hooks.json",
        ):
            with self.subTest(path):
                path.write_text(off)
                self.assertEqual(self.hooks(), [(f"Hooks are switched off in {path}", ["Agents"])])
                self.assertEqual(path.read_text(), off)
                path.write_text(kit_own) if path == self.settings else path.unlink()
        self.assertEqual(self.hooks(), [])

    def test_only_a_managed_file_can_keep_hooks_to_the_organization(self):
        managed, own = self.managed / "managed-settings.json", self.own / "settings.json"
        for settings, off in (
            ({"allowManagedHooksOnly": True}, True),
            ({"strictPluginOnlyCustomization": True}, True),
            ({"strictPluginOnlyCustomization": ["skills", "hooks"]}, True),
            ({"strictPluginOnlyCustomization": ["skills"]}, False),
            ({"strictPluginOnlyCustomization": False, "allowManagedHooksOnly": False}, False),
            ({"disableAllHooks": False}, False),
        ):
            with self.subTest(settings):
                managed.write_text(json.dumps(settings))
                own.write_text(json.dumps(settings))
                self.assertEqual(self.hooks(), [(f"Hooks are switched off in {managed}", ["Agents"])] if off else [])

    def test_a_folder_of_managed_settings_that_cannot_be_listed_says_why(self):
        with mock.patch("os.listdir", side_effect=PermissionError(13, "Permission denied")):
            [found] = check._hooks_off()
        self.assertEqual(found["text"], f"A settings file can't be read: {self.managed / 'managed-settings.d'}")
        self.assertTrue(found["fix"].startswith("Permission denied. "), found["fix"])

    def test_a_settings_file_that_cannot_be_read_is_named_and_stops_nothing(self):
        path = self.own / "settings.json"
        for make in (
            lambda: path.write_text("{"),
            lambda: path.write_text("[]"),
            lambda: path.write_bytes(b"\xff\xfe\x00"),
            lambda: path.mkdir(),
        ):
            make()
            with self.subTest(path.stat()):
                self.assertEqual(self.hooks(), [(f"A settings file can't be read: {path}", [])])
                found = [one["text"] for one in check.find(self.kit / "factory.toml")]
                self.assertIn(f"A settings file can't be read: {path}", found)
                self.assertIn("The settings can't be read", found)
            path.rmdir() if path.is_dir() else path.unlink()
        path.write_text("")
        self.assertEqual(self.hooks(), [])

    def test_the_setup_check_tries_the_guard(self):
        self.part("*-check.sh").write_text("echo CLEAR\n")
        path = self.kit / "factory.toml"
        for text in ("", "[scope", None):
            with self.subTest(text):
                path.unlink() if text is None else path.write_text(text)
                self.assertIn("The guard lets marked files through", [one["text"] for one in check.find(path)])
        self.assertIn("The guard lets marked files through", [one["text"] for one in check.find(check.EXAMPLE)])
