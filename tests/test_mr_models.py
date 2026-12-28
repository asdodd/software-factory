import json
import tempfile
import unittest
from pathlib import Path

from factory import mr_models
from factory.store import read_record, update_record, write_record
from factory.supervisor import Supervisor
from factory.tracker import FileTracker, Scope

BUILD = {"step": "work", "model": "claude-opus-5-6", "effort": "high", "why": ""}
REVIEW = {"step": "review", "model": "claude-haiku-5-5", "effort": "", "why": ""}


class SectionTest(unittest.TestCase):
    def test_the_section_is_added_once_and_the_rest_of_the_text_stays(self):
        first = mr_models.put("## Why\n\nA-1\n", mr_models.section(["Build: opus (high)"]))
        self.assertEqual(
            first, "## Why\n\nA-1\n\n## Models by Step\n\n| Step | Model |\n|---|---|\n| Build | opus (high) |\n"
        )
        text = first + "\n## After\n\nMore.\n"
        second = mr_models.put(text, mr_models.section(["Build: opus (high)", "Review: haiku"]))
        self.assertEqual(second.count("## Models by Step"), 1)
        self.assertIn("| Review | haiku |\n\n## After\n\nMore.\n", second)

    def test_a_section_that_the_host_saved_with_other_line_ends_is_found(self):
        text = mr_models.put("Why", mr_models.section(["Build: opus"])).replace("\n", "\r\n")
        self.assertEqual(mr_models.put(text, mr_models.section(["Build: haiku"])).count("Models by Step"), 1)

    def test_a_new_description_keeps_the_section(self):
        before = mr_models.put("Old", mr_models.section(["Build: opus"]))
        self.assertIn("| Build | opus |", mr_models.carried(before, "New"))
        self.assertEqual(mr_models.carried("Old", "New"), "New")


class TellTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state, self.path = Path(tmp.name) / "state", Path(tmp.name) / "tracker.json"
        mrs = [
            {"repo": "portal", "number": 1, "sha": "a1", "state": "open", "description": "## Why\n\nA-1"},
            {"repo": "portal", "number": 2, "sha": "b2", "state": "merged", "description": "Old"},
        ]
        ticket = {"title": "T", "assignee": "me", "labels": ["ai-ready", "ai-claimed"], "repo": "portal", "mrs": mrs}
        self.path.write_text(json.dumps({"tickets": {"A-1": ticket}}))
        write_record(self.state, "A-1", {"key": "A-1", "started": 0, "heartbeat": 0, "worked": [BUILD]})
        scope = Scope("mine", "me", frozenset({"A"}), frozenset({"portal"}))
        self.sv = Supervisor(FileTracker(self.path, "me"), None, self.state, scope=scope)

    def descriptions(self):
        return [mr["description"] for mr in json.loads(self.path.read_text())["tickets"]["A-1"]["mrs"]]

    def tell(self):
        self.sv.poll(apply=True)
        self.sv.tell_models()
        self.assertEqual(self.sv.errors, [])

    def test_each_open_mr_says_which_model_did_which_step_and_a_new_step_is_added(self):
        self.tell()
        opened, merged = self.descriptions()
        self.assertTrue(opened.startswith("## Why\n\nA-1\n"))
        self.assertIn("| Build | claude-opus-5-6 (high) |", opened)
        self.assertEqual(merged, "Old")
        update_record(self.state, "A-1", lambda r: r["worked"].append(REVIEW))
        self.tell()
        self.assertIn("| Review | claude-haiku-5-5 |", self.descriptions()[0])
        self.assertEqual(len(read_record(self.state, "A-1")["models_told"]), 1)

    def test_an_mr_that_says_it_already_is_not_asked_about_again(self):
        self.tell()
        data = json.loads(self.path.read_text())
        data["tickets"]["A-1"]["mrs"][0]["description"] = "Rewritten by a person"
        self.path.write_text(json.dumps(data))
        self.tell()
        self.assertEqual(self.descriptions()[0], "Rewritten by a person")


if __name__ == "__main__":
    unittest.main()
