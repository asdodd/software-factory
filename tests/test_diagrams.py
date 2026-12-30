import json
import time
import unittest

from factory import diagrams, plan_run, plans
from factory.tracker import named_repos
from tests.test_plans import PlanCase, answer, box

FLOW = """flowchart TD
  a("Start") --> b{"Ready?"}
  b -->|"no"| a
  b -- yes --> c["Send it"]:::new
  subgraph out["Outside"]
    c --> d[Mail]
  end
  class d changed
"""


def drawing(text, kind="flow"):
    return {"kind": kind, "title": "How", "text": text}


class TextTest(unittest.TestCase):
    def test_new_and_changed_parts_get_their_colors_for_the_board(self):
        block = diagrams.shown(FLOW)
        self.assertTrue(block.startswith("```mermaid\nflowchart TD\n"))
        self.assertIn(f"classDef new {diagrams.STYLES['new']}\nclassDef changed {diagrams.STYLES['changed']}\n", block)
        self.assertNotIn("classDef", diagrams.shown("sequenceDiagram\n  a->>b: new"))

    def test_backticks_in_a_diagram_do_not_end_its_block(self):
        block = diagrams.shown('flowchart LR\n  a["\n```\n"]')
        self.assertTrue(block.startswith("````mermaid\n"))
        self.assertTrue(block.endswith("\n````"))

    def test_one_without_text_says_so(self):
        self.assertEqual(diagrams.shown(" \n"), "No text yet.")

    def test_a_long_line_that_leads_nowhere_is_given_up_at_once(self):
        begun = time.monotonic()
        diagrams.markdown([drawing("flowchart LR\n" + "\n" * 3900 + "class a" + " x" * 40)])
        self.assertLess(time.monotonic() - begun, 2)


class InPlansTest(PlanCase):
    def test_a_made_ticket_holds_its_diagrams_as_blocks(self):
        text = 'flowchart LR\n  repo:::new --> b["Waits for: portal-9"]'
        name = self.plan(box("a", diagrams=[drawing(text)]))
        self.ask("make", id=name)
        made = self.tracker.get(plans.read(self.control, name)["boxes"][0]["ticket"])
        block = made.text.split("```mermaid\n")[1].split("\n```")[0]
        self.assertIn("### How", made.text)
        self.assertEqual(block, f"{text}\nclassDef new {diagrams.STYLES['new']}")
        self.assertEqual((made.waits_for, named_repos(made.text, {"portal": "o/portal"})), ([], ("portal",)))

    def test_lines_outside_a_block_still_count(self):
        key = self.tracker.create("portal", "A", "```mermaid\nflowchart LR\n```\nWaits for: portal-9")
        ticket = self.tracker.get(key)
        self.assertEqual(ticket.waits_for, ["portal-9"])

    def test_a_save_keeps_the_persons_text_and_a_run_every_kind_with_text(self):
        name = self.plan(box("a", diagrams=[drawing("not yet"), {"kind": "other", "text": "x"}]))
        self.save(name, plans.read(self.control, name)["boxes"], diagrams=[drawing(FLOW, "architecture")])
        saved = plans.read(self.control, name)
        self.assertEqual((saved["boxes"][0]["diagrams"], saved["diagrams"][0]["text"]), ([drawing("not yet")], FLOW))
        self.save(name, [box("a")])
        self.assertNotIn("diagrams", plans.read(self.control, name)["boxes"][0])
        sent = [drawing(" "), drawing("sequenceDiagram\n  a->>b: hi"), drawing(FLOW)]
        kept = sent[1:]
        ticket = {"id": "a", "title": "A", "text": "New", "done": ["x"], "repo": "portal", "diagrams": sent}
        given = json.dumps({"tickets": [ticket], "diagrams": sent})
        found = plan_run.parse(given, saved, ["portal"])
        self.assertEqual((found["tickets"][0]["diagrams"], found["diagrams"]), (kept, kept))
        self.assertNotIn("diagrams", plan_run.parse(given, saved, ["portal"], ["a"]))
        drafted = plan_run.parse_draft(
            json.dumps(answer(diagrams=sent, tickets=[ticket], links=[])), ["portal"]
        )  # fmt: skip
        self.assertEqual((drafted["diagrams"], drafted["boxes"][0]["diagrams"]), (kept, kept))


if __name__ == "__main__":
    unittest.main()
