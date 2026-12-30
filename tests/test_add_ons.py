import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from factory import add_ons, check, knobs, services
from factory.jira import JiraIssues
from factory.remote import CodeHost, Issues

TEAM_JIRA = """
from factory.jira import JiraIssues

class TeamJira(JiraIssues):
    def create(self, project, title, body):
        return f"{project}-1 for the team"

TICKETS = {"jira": TeamJira, "desk": TeamJira}
"""


class AddOnsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name) / f"add_ons_{self._testMethodName}"
        self.folder.mkdir()
        (self.folder / "__init__.py").touch()
        for patch in (
            mock.patch.object(add_ons, "FOLDER", self.folder),
            mock.patch.object(sys, "path", [tmp.name, *sys.path]),
            mock.patch.dict(add_ons.BROKEN, clear=True),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def merged(self, kind, own):
        with contextlib.redirect_stderr(io.StringIO()):
            return add_ons.merged(kind, own)

    def test_an_add_on_brings_a_tool_or_takes_the_place_of_the_kits(self):
        (self.folder / "tickets_team.py").write_text(TEAM_JIRA)
        found = self.merged("tickets", services.OWN_TICKETS)
        self.assertEqual(set(found), {*services.OWN_TICKETS, "desk"})
        self.assertIs(services.OWN_TICKETS["jira"], JiraIssues)
        cfg = {
            "tickets": {"kind": "desk", "url": "http://desk"},
            "code": {"kind": "github", "projects": {"portal": "org/portal"}},
        }
        with mock.patch.dict(services.TICKETS, found):
            self.assertEqual(services.make_tracker(cfg).issues.create("T", "A", "B"), "T-1 for the team")
            self.assertEqual(services.token_names(cfg), {"DESK_TOKEN", "GITHUB_TOKEN"})

    def test_settings_ask_for_the_address_of_an_added_tool_and_not_of_the_practice_tickets(self):
        (self.folder / "tickets_team.py").write_text(TEAM_JIRA)
        shows = knobs.KNOBS["tickets.url"].when
        with mock.patch.dict(services.TICKETS, self.merged("tickets", {})):
            self.assertTrue(shows({"tickets": {"kind": "desk"}}))
            self.assertFalse(shows({"tickets": {"kind": services.FILE}}))

    def test_one_that_cant_be_used_is_left_out_and_named(self):
        broken = {
            "tickets_typo.py": "import nothing_like_this",
            "tickets_stops.py": "raise SystemExit('no')",
            "tickets_empty.py": "",
            "tickets_list.py": "TICKETS = ['jira']",
        }
        for name, text in broken.items():
            (self.folder / name).write_text(text)
        (self.folder / "tickets_team.py").write_text(TEAM_JIRA)
        self.assertIn("desk", self.merged("tickets", {}))
        self.assertEqual(set(add_ons.BROKEN), set(broken))
        said = [one["text"] for one in check._add_ons()]
        self.assertEqual(len(said), len(broken))
        self.assertIn("The add-on tickets_typo.py can't be used", " ".join(said))


class ShippedTest(unittest.TestCase):
    """The add-ons this kit really holds, which a project adds to."""

    def test_each_can_be_used_and_does_all_that_a_tool_must(self):
        for kind, base in (("tickets", Issues), ("code", CodeHost)):
            wanted = {name for name in vars(base) if not name.startswith("_")}
            for name, tool in add_ons.merged(
                kind, services.OWN_TICKETS if base is Issues else services.OWN_CODE
            ).items():
                with self.subTest(name):
                    self.assertEqual({one for one in wanted if not hasattr(tool, one)} - {"projects"}, set())
        for kind in ("tab", "extra", "probe"):
            add_ons.modules(kind)
        self.assertEqual(add_ons.BROKEN, {})


if __name__ == "__main__":
    unittest.main()
