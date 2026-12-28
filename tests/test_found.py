import json
import os
import tempfile
import time
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from factory import finding, found, knobs, services, setup, tab_settings
from factory.board_tab import Source
from factory.config import load_config
from factory.github import GitHubCode, GitHubIssues
from factory.gitlab import BOT_RETRY_SECONDS, BOTS, GitLabCode, GitLabIssues, _marked
from factory.jira import JiraIssues
from factory.remote import NotFound
from factory.tracker import ServiceError

APART = """[tickets]
kind = "jira"
url = "https://jira.example.com"
[code]
kind = "gitlab"
url = "https://gitlab.example.com"
[code.projects]
portal = "web/portal"
[scope]
user = "asmith"
"""


class Tool:
    """A ticket or code tool that counts what it is asked."""

    def __init__(self, name="a.smith"):
        self.name, self.asked, self.down = name, [], False

    def _say(self, what, answer):
        self.asked.append(what)
        if self.down:
            raise ServiceError("GitLab didn't answer", service="GitLab")
        return answer

    def whoami(self):
        return self._say("whoami", self.name)

    def my_projects(self):
        return self._say("my_projects", ["PROJ"])

    def may_open_mrs(self, repo):
        return self._say(f"may_open_mrs {repo}", repo != "portal")


class FindingTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.config = self.folder / "factory.toml"
        self.tool = Tool()
        for patch in (
            mock.patch.object(services, "code", lambda cfg: self.tool),
            mock.patch.object(services, "tickets", lambda cfg: self.tool),
            mock.patch.object(services, "adopt_tokens", lambda *a: None),
            mock.patch.object(setup, "_remotes", lambda: {"extra": ("gitlab.example.com", "web/extra")}),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def write(self, text):
        self.config.write_text(f'[supervisor]\nstate_dir = "{self.folder / "state"}"\n{text}')

    def tend(self, now=1000.0):
        return finding.tend(str(self.config), now)

    def kept(self):
        return found.read(self.folder / "state")

    def page(self):
        return tab_settings.view(Source(str(self.config), self.config, self.config, self.config), 0)

    def test_your_account_in_the_code_tool_is_used_and_its_source_shown(self):
        self.write(APART)
        self.assertTrue(self.tend())
        self.assertEqual(load_config(self.config)["scope"]["people"], ["a.smith"])
        page = self.page()
        self.assertIn(">a.smith</textarea>", page)
        self.assertIn("Found: your GitLab account. Not in factory.toml.", page)

    def test_the_file_wins_also_when_it_says_nobody(self):
        for said in ('people = ["other"]\n', "people = []\n"):
            self.write(APART)
            self.tend()
            self.write(APART + said)
            self.assertEqual(load_config(self.config)["scope"]["people"], tomllib.loads(said)["people"])

    def test_one_found_in_another_code_tool_no_longer_holds(self):
        self.write(APART)
        self.tend()
        self.write(APART.replace("gitlab.example.com", "git.example.org"))
        self.assertNotIn("people", load_config(self.config)["scope"])

    def test_what_is_only_suggested_changes_nothing_until_it_is_used(self):
        self.write(APART.replace('user = "asmith"\n', ""))
        self.tend()
        cfg = load_config(self.config)
        for key in ("user", "projects"):
            self.assertNotIn(key, cfg["scope"])
        self.assertNotIn("branch_only", cfg["code"])
        self.assertEqual(list(cfg["code"]["projects"]), ["portal"])
        page = self.page()
        for said in (
            "Suggested: a.smith, from your Jira account.",
            "Suggested: PROJ, from the open tickets assigned to you.",
            "Suggested: add extra=web/extra, from the clones in repos/.",
            "Suggested: add portal, from GitLab, which lets you open no MRs there.",
            'data-use="portal, extra=web/extra"',
            "others on it share",
        ):
            self.assertIn(said, page)
        with mock.patch.dict(os.environ, clear=True):
            knobs.command(str(self.config), json.dumps({"scope.user": "a.smith"}))
        self.assertEqual(load_config(self.config)["scope"]["user"], "a.smith")

    def test_it_asks_once_a_day_and_only_for_what_is_missing(self):
        self.write(APART + 'projects = ["OPS"]\npeople = ["x"]\n')
        self.tend()
        self.assertEqual(self.tool.asked, ["may_open_mrs portal"])
        self.tend(1100.0)
        self.assertEqual(len(self.tool.asked), 1)
        self.tend(1000.0 + finding.EVERY_SECONDS)
        self.assertEqual(len(self.tool.asked), 2)

    def test_a_tool_that_cant_be_reached_keeps_the_last_value_and_says_so(self):
        self.write(APART)
        self.tend()
        self.tool.down = True
        self.assertFalse(self.tend(1000.0 + finding.EVERY_SECONDS))
        one = self.kept()["scope.people"]
        self.assertEqual((one.value, one.failed), (["a.smith"], "GitLab didn't answer"))
        self.assertEqual(load_config(self.config)["scope"]["people"], ["a.smith"])
        self.assertIn("The last look didn&#x27;t work: GitLab didn&#x27;t answer. This was found on", self.page())
        self.tool.down = False
        self.tend(1000.0 + finding.EVERY_SECONDS + finding.RETRY_SECONDS)
        self.assertEqual(self.kept()["scope.people"].failed, "")

    def test_an_error_that_quotes_something_is_not_kept(self):
        self.write(APART)
        self.tool.whoami = mock.Mock(side_effect=ValueError("secret-token"))
        self.tend()
        self.assertNotIn("secret-token", (self.folder / "state" / "found.json").read_text())

    def test_the_agents_suggested_are_the_smaller_of_cores_and_memory(self):
        self.assertEqual(finding.suggested_agents(8, 8 * 2**30), 2)
        self.assertEqual(finding.suggested_agents(4, 64 * 2**30), 2)
        self.assertEqual(finding.suggested_agents(1, 2**30), 1)


class Api:
    """Answers by path, and keeps what was asked."""

    url = "https://tool.example.com"

    def __init__(self, answers):
        self.answers, self.asked = answers, []

    def call(self, method, path, body=None, **params):
        self.asked.append(path)
        if path not in self.answers:
            raise NotFound(path)
        return self.answers[path]

    def pages(self, path, *args, **params):
        return self.call("GET", path)


class AdapterTest(unittest.TestCase):
    def setUp(self):
        BOTS.clear()

    def test_each_tool_says_whose_token_it_has_and_a_bot_is_nobody(self):
        def github(kind):
            return GitHubCode(Api({"/user": {"login": "me", "type": kind}}), {}).whoami()

        self.assertEqual((github("User"), github("Bot")), ("me", ""))
        gitlab = GitLabIssues(Api({"/api/v4/user": {"username": "me", "bot": True}}), mock.Mock())
        self.assertEqual(gitlab.whoami(), "")
        self.assertEqual(JiraIssues(Api({"/rest/api/2/myself": {"name": "me"}}), []).whoami(), "me")

    def test_jira_names_the_projects_of_your_open_tickets(self):
        pages = [{"issues": [{"key": "B-2"}, {"key": "B-3"}], "total": 3}, {"issues": [{"key": "A-1"}], "total": 3}]
        api = mock.Mock()
        api.call.side_effect = lambda *a, startAt, **k: pages[startAt // 2]
        self.assertEqual(JiraIssues(api, []).my_projects(), ["A", "B"])

    def test_where_no_mr_can_be_opened(self):
        base = "/api/v4/projects/web%2Fportal"
        for raw, may in (
            ({"permissions": {"project_access": {"access_level": 30}, "group_access": None}}, True),
            ({"permissions": {"project_access": {"access_level": 20}}}, False),
            ({"merge_requests_access_level": "disabled"}, False),
            ({}, True),
        ):
            self.assertIs(GitLabCode(Api({base: raw}), {"portal": "web/portal"}).may_open_mrs("portal"), may, raw)
        for raw, may in (({"has_pull_requests": False}, False), ({}, True)):
            code = GitHubCode(Api({"/repos/me/kit": raw}), {"kit": "me/kit"})
            self.assertIs(code.may_open_mrs("kit"), may, raw)

    def test_a_bots_comment_is_marked_and_its_account_is_asked_about_once(self):
        def note(number, user, account):
            at = "2026-01-01T00:00:00+00:00"
            author = {"username": user, "id": account}
            return {"id": number, "created_at": at, "author": author, "body": "hello", "system": False}

        homes = mock.Mock()
        homes.find.return_value = ("web/portal", "1")
        api = Api({
            "/api/v4/projects/web%2Fportal/issues/1/notes": [note(1, "cov", 7), note(2, "ann", 8), note(3, "cov", 7)],
            "/api/v4/users/7": {"bot": True},
            "/api/v4/users/8": {"bot": False},
        })
        said = GitLabIssues(api, homes).comments("portal-1")
        self.assertEqual([c.get("bot") for c in said], ["GitLab", None, "GitLab"])
        self.assertEqual(api.asked.count("/api/v4/users/7"), 1)
        raw = {"id": 1, "created_at": "2026-01-01T00:00:00+00:00", "user": {"login": "cov", "type": "Bot"}, "body": ""}
        github = GitHubIssues(Api({"/repos/me/kit/issues/1/comments": [raw]}), homes)
        homes.find.return_value = ("me/kit", "1")
        self.assertEqual(github.comments("kit-1")[0]["bot"], "GitHub")

    def test_a_refused_bot_lookup_is_not_asked_again_at_once(self):
        api = Api({})
        for _ in range(3):
            self.assertEqual(_marked(api, {"id": 7}), {})
        self.assertEqual(api.asked, ["/api/v4/users/7"])
        with mock.patch("time.monotonic", return_value=time.monotonic() + BOT_RETRY_SECONDS):
            _marked(api, {"id": 7})
        self.assertEqual(len(api.asked), 2)


if __name__ == "__main__":
    unittest.main()
