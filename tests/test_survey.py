import unittest

from factory import survey
from tests.test_tool import ToolCase


def someone(name, key="login"):
    return {key: name}


class GitHubSurveyTest(ToolCase):
    kind = "github"

    def routes(self):
        repo = "/repos/org/portal"
        issue = {
            "title": "Export fails",
            "state": "closed",
            "state_reason": "completed",
            "body": "## Steps\n1. Go\n\n**Expected:**\nIt works\n<!-- ## Hidden -->",
            "labels": [{"name": "bug"}],
            "assignees": [someone("ann")],
            "type": {"name": "Bug"},
            "milestone": None,
        }
        pull = {
            "number": 7,
            "title": "Fix export",
            "merged_at": "2026-01-01T00:00:00Z",
            "body": "## Why\nIt broke",
            "labels": [],
            "user": someone("ann"),
            "assignees": [],
            "requested_reviewers": [],
            "milestone": None,
            "base": {"ref": "main"},
        }
        return {
            ("GET", repo + "/issues"): lambda m, q, b: [
                issue,
                {**issue, "assignees": [], "body": "## Steps\n2. Go"},
                *[{**issue, "pull_request": {}, "title": "An MR"}] * 99,
                {**issue, "assignees": [], "body": "", "title": "On the second page"},
            ],
            ("GET", repo + "/labels"): lambda m, q, b: [
                {"name": "bug", "description": "Something is broken"},
                {"name": "release-now", "description": None},
            ],
            ("GET", repo + "/pulls"): lambda m, q, b: [pull, {**pull, "number": 8, "merged_at": None}],
            ("GET", repo + "/pulls/[78]/reviews"): lambda m, q, b: [{"user": someone("bob")}, {"user": someone("ann")}],
        }

    def test_tickets_are_counted_with_what_the_tool_says_of_each_label(self):
        said = self.run_tool("survey", "tickets", "portal")
        for line in (
            "portal: tickets looked at, the last changed first: 3",
            "States: closed completed 3",
            "  bug: 3, 'Something is broken'",
            "On none of these: release-now",
            "Assigned to: ann 1. Nobody: 2",
            "  Type: 3. Bug 3",
            "Headings in the text of more than one: Steps 2",
        ):
            self.assertIn(line, said)
        self.assertNotIn("An MR", said)
        self.assertEqual({method for method, *_ in self.service.requests}, {"GET"})

    def test_mrs_say_who_reviewed_but_not_the_author(self):
        said = self.run_tool("survey", "mrs")
        self.assertIn("States: merged 1, closed 1", said)
        self.assertIn("Reviewers: bob 2. Nobody: 0", said)
        self.assertIn("  Target branch: 2. main 2", said)

    def test_only_what_the_settings_name_is_looked_at(self):
        with self.assertRaisesRegex(SystemExit, "secret is none of the settings' repos: portal"):
            self.run_tool("survey", "mrs", "secret")
        self.assertEqual(self.service.requests, [])


class GitLabSurveyTest(ToolCase):
    kind, header = "gitlab", "PRIVATE-TOKEN"

    def routes(self):
        repo = "/api/v4/projects/org/portal"
        raw = {
            "title": "Fix export",
            "state": "merged",
            "description": None,
            "labels": ["team::web"],
            "assignees": [someone("ann", "username")],
            "reviewers": [someone("bob", "username")],
            "target_branch": "main",
            "squash": True,
        }
        issue = {**raw, "state": "opened", "issue_type": "incident", "weight": 3, "reviewers": None}
        return {
            ("GET", repo + "/merge_requests"): lambda m, q, b: [raw] if q["state"] == "merged" else [],
            ("GET", repo + "/issues"): lambda m, q, b: [issue],
            ("GET", repo + "/labels"): lambda m, q, b: [{"name": "team::web", "description": "The web team"}],
        }

    def test_mrs_and_tickets_are_counted(self):
        said = self.run_tool("survey", "mrs", "portal")
        for line in ("team::web: 1, 'The web team'", "Reviewers: bob 1", "Squash: 1. True 1", "No text at all: 1"):
            self.assertIn(line, said)
        said = self.run_tool("survey", "tickets", "portal")
        for line in ("States: opened 1", "Type: 1. incident 1", "Weight: 1. 3 1"):
            self.assertIn(line, said)


class JiraSurveyTest(ToolCase):
    kind = "github"
    tickets = 'kind = "jira"\nurl = "{url}"\ntoken_env = "TEST_TOKEN"\n[scope]\nprojects = ["PROJ"]'

    def setUp(self):
        super().setUp()
        self.config.write_text(self.config.read_text().replace("{url}", self.service.url))

    def routes(self):
        fields = {
            "summary": "Export fails",
            "status": {"name": "In Review"},
            "description": "h2. Steps\nGo",
            "labels": ["web"],
            "assignee": {"displayName": "Ann Lee", "name": "alee"},
            "issuetype": {"name": "Bug"},
            "customfield_10": {"value": "Payments"},
            "customfield_11": None,
            "issuelinks": [{"type": {"inward": "is blocked by", "outward": "blocks"}, "inwardIssue": {}}],
        }
        return {
            ("GET", "/rest/api/2/field"): lambda m, q, b: FIELDS,
            ("GET", "/rest/api/2/search"): lambda m, q, b: {
                "total": 1,
                "issues": [{"key": "PROJ-1", "fields": fields}],
            },
            ("GET", "/rest/api/2/project/PROJ/statuses"): lambda m, q, b: STATUSES,
            ("GET", "/rest/api/2/project/PROJ"): lambda m, q, b: {
                "issueTypes": [{"id": "1", "name": "Bug", "subtask": False}]
            },
            ("GET", "/rest/api/2/issue/createmeta/PROJ/issuetypes/1"): lambda m, q, b: {
                "total": 1,
                "values": [{"name": "Team", "fieldId": "customfield_10", "required": True}],
            },
        }

    def test_custom_fields_states_links_and_what_a_new_ticket_needs(self):
        said = self.run_tool("survey", "tickets")
        for line in (
            "PROJ: tickets looked at, the last changed first: 1",
            "  Team: 1. Payments 1",
            "Ids of the custom fields: Team is customfield_10",
            "A Bug can be: To Do, In Review",
            "A new Bug also needs: Team",
            "Links: is blocked by 1",
        ):
            self.assertIn(line, said)
        self.assertNotIn("Size", said)
        self.assertNotIn("Headings", said)


FIELDS = [
    {"id": "issuetype", "name": "Issue Type"},
    {"id": "customfield_10", "name": "Team"},
    {"id": "customfield_11", "name": "Size"},
]
STATUSES = [{"name": "Bug", "statuses": [{"name": "To Do"}, {"name": "In Review"}]}]


class BitbucketSurveyTest(ToolCase):
    kind = "bitbucket"
    tickets = 'kind = "jira"\nurl = "http://jira"'

    def routes(self):
        raw = {
            "title": "Fix export",
            "description": "Why",
            "reviewers": [{"user": {"name": "bob"}}],
            "toRef": {"displayId": "main"},
        }
        path = "/rest/api/latest/projects/org/repos/portal/pull-requests"
        return {("GET", path): lambda m, q, b: {"values": [raw], "isLastPage": True}}

    def test_mrs_are_counted(self):
        said = self.run_tool("survey", "mrs")
        for line in ("Reviewers: bob 1", "Target branch: 1. main 1"):
            self.assertIn(line, said)


class BitbucketCloudSurveyTest(ToolCase):
    kind = "bitbucket-cloud"
    tickets = 'kind = "jira"\nurl = "http://jira"'

    def routes(self):
        raw = {
            "title": "Fix export",
            "description": "",
            "reviewers": [{"nickname": "bob"}],
            "destination": {"branch": {"name": "main"}},
        }
        return {("GET", "/repositories/org/portal/pullrequests"): lambda m, q, b: {"values": [raw]}}

    def test_mrs_are_counted(self):
        said = self.run_tool("survey", "mrs")
        for line in ("Reviewers: bob 1", "Target branch: 1. main 1", "No text at all: 1"):
            self.assertIn(line, said)


class OwnSurveyTest(unittest.TestCase):
    def test_a_tool_that_brings_its_own_survey_is_asked(self):
        class Desk:
            def survey(self, name):
                return survey.Survey([survey.Seen(f"From {name}", "open")])

        self.assertIn("From HELP", survey.text("HELP", "tickets", survey.look(Desk(), "HELP")))
        self.assertIsNone(survey.look(object(), "HELP"))


del ToolCase

if __name__ == "__main__":
    unittest.main()
