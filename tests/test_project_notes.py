import tempfile
import unittest
from pathlib import Path

from factory import inbox, project_notes
from factory.store import write_record
from tests.test_agent import FAKE, Runner, json, sys


class NotesTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.kit = Path(tmp.name)

    def write(self, *names):
        for name in names:
            path = self.kit / "repo_profiles" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("# Notes\n")

    def test_notes_are_found_for_all_repos_for_a_group_and_for_one(self):
        self.write("shared/TICKETS.md", "portal+billing/REPOS.md", "search+ops/REPOS.md", "portal/TICKETS.md")
        root = self.kit / "repo_profiles"
        self.assertEqual(
            [str(path.relative_to(root)) for path in project_notes.found(["portal"], self.kit)],
            ["shared/TICKETS.md", "portal+billing/REPOS.md", "portal/TICKETS.md"],
        )
        self.assertEqual(project_notes.note(["search"], self.kit / "none"), "")

    def test_an_agent_is_told_the_way_the_person_chose_when_it_wakes(self):
        self.write("shared/REPOS.md")
        state, log = self.kit / "state", self.kit / "calls.log"
        write_record(state, "A-1", {"key": "A-1", "started": 0, "heartbeat": 0})
        agent = {"first": [sys.executable, "-c", FAKE, str(log), "first", "{prompt}"]}
        for chosen, said in (
            (None, "chose to follow it"),
            ("answer", "chose not to copy it"),
            (3, "chose to follow it"),
        ):
            cfg = {"code": {"mr_template": chosen}, "scope": {"repos": ["portal"]}}

            def about(cfg=cfg):
                return "\n".join(
                    [project_notes.note(cfg["scope"]["repos"], self.kit), project_notes.template_note(cfg)]
                )

            with self.subTest(chosen):
                runner = Runner(
                    "A-1", state, max_agents=1, agent={**agent, "resume": agent["first"]}, about_project=about
                )
                inbox.enqueue(state, "A-1", "start", "Start it.")
                self.assertTrue(runner.once())
                prompt = json.dumps(json.loads(log.read_text().splitlines()[-1]))
                self.assertIn(said, prompt)
                self.assertIn(str(self.kit / "repo_profiles/shared/REPOS.md"), prompt)


if __name__ == "__main__":
    unittest.main()
