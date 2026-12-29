"""An open ticket about the same problem of an environment is found and shown before another is made."""

import json
import unittest
from unittest import mock

from factory import board_views, investigate, recurring, similar, suggestions
from factory.github import GitHubIssues
from factory.gitlab import GitLabIssues
from factory.jira import JiraIssues
from factory.remote import Homes, Rest
from factory.store import environments_dir
from factory.tracker import ServiceError
from tests.test_recurring import RecurringCase
from tests.test_suggestions import STEP, KeptTest
from tests.test_trackers import FakeService

DOWN = similar.Problem(("Test",), ("Portal",), "Connection refused by the upstream gateway Test: Portal is down")
CPU = similar.Problem(("Test",), ("Portal CPU",), "CPUUtilization 93 Test: Portal CPU is over its limit")


class LikenessTest(unittest.TestCase):
    def test_the_same_problem_in_other_words(self):
        for problem, text in (
            (DOWN, "The portal is unreachable\nNobody can sign in since this morning."),
            (DOWN, "Portal won't load on the test machines"),
            (CPU, "Processor load on the portal servers is maxed out"),
            (CPU, "Portal CPU spikes every night"),
            (DOWN, "Upstream gateway refuses every connection in Test"),
        ):
            with self.subTest(text=text):
                self.assertGreater(similar.likeness(problem, text), 0)

    def test_an_unrelated_ticket_about_the_same_service(self):
        for problem, text in (
            (DOWN, "Add a dark mode to the portal"),
            (DOWN, "Portal: export the test results as CSV"),
            (CPU, "Show how many CPU cores a machine has on the portal"),
            (CPU, "The portal is down"),
            (DOWN, "Billing is down in Test"),
        ):
            with self.subTest(text=text):
                self.assertEqual(similar.likeness(problem, text), 0)

    def test_a_name_that_says_what_is_wrong_needs_the_environment_too(self):
        alarm = similar.Problem(("Ops",), ("portal-5xx-errors",), "Threshold Crossed Ops: the alarm is on")
        self.assertGreater(similar.likeness(alarm, "Portal answers with 5xx errors on Ops"), 0)
        self.assertEqual(similar.likeness(alarm, "Portal: list past errors on a new page"), 0)

    def test_a_suggestion_names_what_it_is_about(self):
        results = [
            {"environment": "Test", "check": "Alarms", "name": "portal-5xx-errors", "status": "bad"},
            {"environment": "Test", "check": "Stacks", "name": "search", "status": "ok"},
        ]
        text = "Stop the portal 5xx errors by raising the pool size"
        self.assertEqual(similar.named_in(text, results), ["Test|Alarms|portal-5xx-errors"])
        self.assertEqual(similar.named_in("Rename the search helper", results), [])


class BeforeTicketTest(KeptTest):
    def add(self, title, **more):
        data = json.loads(self.tracker.path.read_text())
        key = f"SIM-{len(data['tickets']) + 1}"
        data["tickets"][key] = {"title": title, "text": title, "status": "To Do", "url": f"http://t/{key}", **more}
        self.tracker.path.write_text(json.dumps(data))
        return key

    def asked(self, **more):
        return {"title": "Live: Portal", "suggested": ["Live|Portal|Portal"], **more}

    def before(self, **more):
        said = suggestions.before_ticket(str(self.config), self.asked(**more), self.tracker, self.scope, self.at)
        return json.loads(said.removeprefix(similar.SIMILAR)) if said.startswith(similar.SIMILAR) else said

    def test_look_alikes_are_listed_until_the_person_picks(self):
        self.look()
        key = self.add("Portal is unreachable")
        self.add("Portal is unreachable", closed=True)
        self.add("Add a dark mode to the portal")
        listed = {"key": key, "title": "Portal is unreachable", "status": "To Do", "url": f"http://t/{key}"}
        self.assertEqual(self.before(), {"tickets": [listed]})
        self.assertEqual(self.before(anyway=True), "")
        self.assertIn(key, self.before(use=key))
        self.assertIn(f">{key}</a> is open", self.page())
        self.assertNotIn("data-ticket", self.page())

    def test_nothing_alike_or_no_environment_goes_on_to_make_it(self):
        self.look()
        self.add("Add a dark mode to the portal")
        self.assertEqual(self.before(), "")
        self.assertEqual(suggestions.before_ticket(str(self.config), {"title": "x"}, self.tracker, self.scope), "")

    def test_a_closed_or_unknown_ticket_is_not_kept(self):
        self.look()
        closed = self.add("Portal is down", closed=True)
        for key in (closed, "SIM-99"):
            with self.assertRaises(SystemExit):
                self.before(use=key)

    def test_a_search_that_fails_is_said_and_the_ticket_can_still_be_made(self):
        self.look()
        self.tracker.path.write_text(json.dumps({"tickets": {}, "down": "Jira"}))
        said = self.before()
        self.assertEqual((said["failed"], said["tickets"]), ("Jira did not answer", []))
        self.assertEqual(self.before(anyway=True), "")


class RecurringSimilarTest(RecurringCase):
    THING = "Live|Portal|Portal"

    def setUp(self):
        super().setUp()
        environments_dir(self.state).mkdir(parents=True, exist_ok=True)
        result = {"environment": "Live", "check": "Portal", "name": "Portal", "status": "bad", "detail": "No answer"}
        (environments_dir(self.state) / "now.json").write_text(json.dumps({"at": STEP, "results": [result]}))
        data = self.data()
        data["tickets"]["portal-1"] = {"title": "The portal is unreachable", "text": "The portal is unreachable"}
        self.tracker_path.write_text(json.dumps(data))

    def about(self, **more):
        task = self.add(**more)
        self.item(task, things=[self.THING])
        return task

    def command(self, **given):
        return self.sv.recurring.command({"do": "ticket", "item": "ab12", "as": "mr", **given})

    def test_a_suggestion_about_an_environment_is_checked_before_it_becomes_a_ticket(self):
        self.about()
        self.assertTrue(self.command().startswith(similar.SIMILAR))
        self.assertEqual(list(self.data()["tickets"]), ["portal-1"])
        self.assertIn("Made portal-2", self.command(anyway=True))
        self.assertEqual(suggestions.read(self.state)["tickets"][self.THING]["key"], "portal-2")

    def test_picking_the_open_ticket_puts_the_suggestion_away(self):
        self.about()
        self.command(use="portal-1")
        self.assertEqual(recurring.read_item(self.state, "ab12")["state"], "ticket")
        self.assertEqual(list(self.data()["tickets"]), ["portal-1"])
        self.assertEqual(suggestions.read(self.state)["tickets"][self.THING]["key"], "portal-1")

    def test_a_ticket_that_is_not_there_is_not_picked(self):
        self.about()
        with self.assertRaises(SystemExit):
            self.command(use="portal-99")
        self.assertEqual(recurring.read_item(self.state, "ab12")["state"], "new")

    def test_a_draft_task_leaves_it_for_the_person_and_searches_nothing(self):
        task = self.add(output="draft_mr")
        item = self.item(task, things=[self.THING], branch="ai/recur-ab12")
        with mock.patch.object(self.tracker, "search", wraps=self.tracker.search) as search:
            self.sv.recurring.promote_drafts(lambda what, e: self.fail(f"{what}: {e}"))
            self.assertEqual(search.call_count, 0)
            self.assertEqual(recurring.read_item(self.state, "ab12")["state"], "new")
            self.assertIn("It waits for you", board_views._item(item, task))
            self.assertTrue(self.command().startswith(similar.SIMILAR))
            self.assertEqual(search.call_count, 1)

    def test_picking_for_a_built_item_keeps_its_branch_on_the_way_to_an_mr(self):
        self.about()
        recurring.write_item(self.state, {**recurring.read_item(self.state, "ab12"), "branch": "ai/recur-ab12"})
        self.assertIn("ai/recur-ab12", self.command(use="portal-1"))
        self.sv.recurring.sweep(lambda what, e: self.fail(f"{what}: {e}"))
        item = recurring.read_item(self.state, "ab12")
        self.assertEqual((item["state"], item["branch"]), ("new", "ai/recur-ab12"))
        self.assertNotIn("deleted", self.data())
        self.assertEqual(suggestions.read(self.state)["tickets"][self.THING]["key"], "portal-1")
        self.command(anyway=True)
        self.assertEqual(suggestions.read(self.state)["tickets"][self.THING]["key"], "portal-2")
        self.assertEqual(self.data()["moved"], [["portal", "ai/recur-ab12", "ai/portal-2"]])

    def test_an_agents_look_hands_its_things_to_what_it_suggests(self):
        investigate.ask_cause(self.state, "ab12", "Live: Portal is down", "- no answer", "portal", 1.0, [self.THING])
        self.assertEqual(investigate.looks(self.state)["fix:ab12"]["things"], [self.THING])


class SearchTest(unittest.TestCase):
    """What each ticket tool is asked, against a stand-in for its service."""

    def serve(self, route, answer):
        service = FakeService({("GET", route): lambda m, q, b: answer}, "Authorization")
        self.addCleanup(service.close)
        return service, Rest(service.url, "PATH")

    def test_jira_takes_one_request_for_every_project_and_word(self):
        fields = {"labels": [], "summary": "Portal down", "status": {"name": "Open", "statusCategory": {"key": "new"}}}
        service, api = self.serve("/rest/api/2/search", {"issues": [{"key": "P-1", "fields": fields}], "total": 500})
        [found] = JiraIssues(api, []).search(["P", "Q"], ["portal", "cpu"])
        self.assertEqual((found.key, found.title, found.status), ("P-1", "Portal down", "Open"))
        self.assertEqual(len(service.requests), 1)
        self.assertEqual(
            service.queries[0]["jql"],
            ['project in ("P", "Q") AND statusCategory != Done AND (text ~ "portal" OR text ~ "cpu")'
             " ORDER BY updated DESC"],
        )  # fmt: skip

    def test_github_takes_one_request_and_names_the_scopes_repos(self):
        raw = {
            "number": 12, "state": "open", "title": "Portal down", "body": "", "labels": [], "assignees": [],
            "html_url": "https://github.x/org/portal/issues/12",
            "repository_url": "https://api.github.x/repos/org/portal",
        }  # fmt: skip
        service, api = self.serve("/search/issues", {"items": [raw]})
        homes = Homes({"portal": "org/portal", "billing": "org/billing", "other": "org/other"})
        [found] = GitHubIssues(api, homes).search(["billing", "portal"], ["portal", "cpu"])
        self.assertEqual((found.key, found.url), ("portal-12", raw["html_url"]))
        self.assertEqual(len(service.requests), 1)
        self.assertEqual(
            service.queries[0]["q"], ['repo:org/billing repo:org/portal is:issue is:open "portal" OR "cpu"']
        )

    def test_gitlab_takes_a_request_a_word_and_keeps_its_projects(self):
        issue = {
            "iid": 3, "state": "opened", "title": "Portal down", "description": None, "labels": [], "assignees": [],
            "web_url": "https://gitlab.x/web/portal/-/issues/3", "created_at": "2026-01-01T00:00:00+00:00",
            "references": {"full": "web/portal#3"},
        }  # fmt: skip
        elsewhere = {**issue, "references": {"full": "web/secret#1"}}
        for paths, route in (
            ({"portal": "web/portal"}, "/api/v4/projects/web/portal/issues"),
            ({"portal": "web/portal", "billing": "web/billing"}, "/api/v4/groups/web/issues"),
            ({"portal": "web/portal", "billing": "pay/billing"}, "/api/v4/issues"),
        ):
            with self.subTest(route=route):
                service, api = self.serve(route, [issue, elsewhere])
                found = GitLabIssues(api, Homes(paths)).search(sorted(paths), ["portal", "cpu"])
                self.assertEqual([one.key for one in found], ["portal-3"])
                self.assertEqual([one["search"] for one in service.queries], [["portal"], ["cpu"]])

    def test_a_service_that_refuses_raises_what_the_person_is_told(self):
        _, api = self.serve("/nothing", [])
        with self.assertRaises(ServiceError):
            GitLabIssues(api, Homes({"portal": "web/portal"})).search(["portal"], ["portal"])


if __name__ == "__main__":
    unittest.main()
