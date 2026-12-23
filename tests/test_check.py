"""The setup check, against services that answer, refuse or are not there."""

import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from factory import check

SETTINGS = """
[scope]
user = "alex"
mode = "mine"
projects = ["PROJ"]
repos = ["portal"]
[launcher]
start = ["sh", "-c", "true"]
stop = ["sh", "-c", "true"]
[tracker]
kind = "jira+gitlab"
[tracker.jira]
url = "{jira}"
repo_field = "components"
[tracker.gitlab]
url = "{gitlab}"
[tracker.projects]
portal = "group/portal"
[agent]
first = ["sh"]
"""
ANSWERS = {"/rest/api/2/myself": 200, "/rest/api/2/project/PROJ": 200, "/api/v4/user": 200,
           "/api/v4/projects/group%2Fportal": 200}


class CheckTest(unittest.TestCase):
    def setUp(self):
        self.answers = answers = dict(ANSWERS)

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(answers.get(self.path, 404))
                self.end_headers()
                self.wfile.write(b"{}")

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "factory.toml"
        self.path.write_text(SETTINGS.format(jira=self.url, gitlab=self.url))

    def find(self, **tokens):
        with mock.patch.dict(os.environ, {"JIRA_TOKEN": "one", "GITLAB_TOKEN": "two", **tokens}):
            return [(one["text"], one["fix"]) for one in check.find(self.path)]

    def test_a_setup_that_works_has_no_issues(self):
        self.assertEqual(self.find(), [])

    def test_a_refused_token_is_one_issue_that_names_the_token(self):
        for status, text in ((401, "Jira refused the token"), (403, "Jira denied access"),
                             (503, "Jira has a problem (HTTP 503)")):
            with self.subTest(status):
                self.answers["/rest/api/2/myself"] = status
                [(said, fix)] = self.find()
                self.assertEqual(said, text)
                self.assertIn("JIRA_TOKEN", fix)

    def test_a_repo_the_token_cannot_see_is_named(self):
        self.answers["/api/v4/projects/group%2Fportal"] = 404
        [(text, fix)] = self.find()
        self.assertEqual(text, "GitLab doesn't show repo portal")
        self.assertIn("the token can't see it", fix)

    def test_a_service_that_is_not_there_does_not_hide_the_other(self):
        self.path.write_text(SETTINGS.format(jira="http://127.0.0.1:1", gitlab=self.url))
        self.answers["/api/v4/user"] = 401
        self.assertEqual([text for text, _ in self.find()], ["Jira did not answer", "GitLab refused the token"])

    def test_each_issue_concerns_the_services_it_stops(self):
        text = self.path.read_text()
        for old, new, concerned in (("", "", []), ('first = ["sh"]', 'first = ["not-installed"]', ["Agents"]),
                                    ('start = ["sh"', 'start = ["not-installed"', ["Agents"]),
                                    ('repo_field = "components"', "", []),
                                    ('kind = "jira+gitlab"', 'kind = ""', ["Jira", "GitLab"]),
                                    ("[scope]", "[scope", ["Jira", "GitLab", "Agents"])):
            with self.subTest(new):
                self.path.write_text(text.replace(old, new) if old else text)
                self.find()
                with mock.patch.dict(os.environ, {"JIRA_TOKEN": "one", "GITLAB_TOKEN": "two"}):
                    found = check.find(self.path)
                self.assertEqual([name for name in check.services(self.path)
                                  if any(check.concerns(name, one) for one in found)], concerned)

    def test_a_token_never_shows_in_an_issue(self):
        found = self.find(JIRA_TOKEN="hush\nhush")
        self.assertEqual([text for text, _ in found], ["Jira's url or token can't be used"])
        self.assertNotIn("hush", str(found))

    def test_a_missing_token_and_unfilled_settings_are_named(self):
        self.path.write_text(SETTINGS.format(jira="<your Jira>", gitlab=self.url))
        with mock.patch.dict(os.environ, {"JIRA_TOKEN": "one"}):
            os.environ.pop("GITLAB_TOKEN", None)
            found = {one["text"]: one["fix"] for one in check.find(self.path)}
        self.assertIn("tracker.jira.url", found["Some settings still hold a placeholder"])
        self.assertIn("GITLAB_TOKEN", found["GitLab's token is missing"])

    def test_the_example_and_a_missing_or_broken_file_are_issues(self):
        self.assertIn("example setup", check.find(check.EXAMPLE)[0]["text"])
        for text in ("[scope", None):
            self.path.write_text(text) if text else self.path.unlink()
            self.assertEqual([text for text, _ in self.find()], ["The settings can't be read"])

    def test_settings_with_missing_parts_are_an_issue_and_not_a_crash(self):
        for tracker in ('kind = "jira+gitlab"', 'kind = "github"',
                        'kind = "jira+gitlab"\njira = 1\ngitlab = 1\nprojects = 1'):
            with self.subTest(tracker):
                self.path.write_text(f"[tracker]\n{tracker}\n")
                self.assertTrue(any("tracker's settings" in text for text, _ in self.find()))
