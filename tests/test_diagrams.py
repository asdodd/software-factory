import json
import re
import time
import unittest
from html import unescape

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


def words(svg):
    return unescape(" ".join(re.findall(r">([^<>]+)<", svg)))


def drawing(text, kind="flow"):
    return {"kind": kind, "title": "How", "text": text}


class ParseTest(unittest.TestCase):
    def test_the_part_of_mermaid_that_is_asked_for_is_read(self):
        graph = diagrams.parse(FLOW)
        self.assertEqual(
            [(name, node.label, node.shape, node.mark) for name, node in graph.nodes.items()],
            [("a", "Start", "round", ""), ("b", "Ready?", "diamond", ""), ("c", "Send it", "box", "new"),
             ("d", "Mail", "box", "changed")],
        )  # fmt: skip
        self.assertEqual([(e.first, e.then, e.label) for e in graph.edges][1:3], [("b", "a", "no"), ("b", "c", "yes")])
        self.assertEqual((graph.across, graph.titles[1:], graph.nodes["d"].group), (False, ["Outside"], 1))
        self.assertTrue(diagrams.parse("flowchart LR\n  a --> b --> c;").across)

    def test_what_mermaid_or_the_board_can_not_draw_is_not_read(self):
        for text in (
            "sequenceDiagram\n  a->>b: hi",
            "flowchart LR\n  a ==> b",
            "flowchart LR\n  a[Read (all)]",
            "flowchart LR\n  end --> b",
            "flowchart LR\n  subgraph x\n  a",
            "flowchart LR",
            "flowchart LR\n" + "\n".join(f"  n{i}" for i in range(diagrams.MOST_NODES + 1)),
            "flowchart LR\n  a" + " " * diagrams.TEXT_CHARS + "\n  b",
        ):
            self.assertIsNone(diagrams.parse(text), text[:60])

    def test_a_long_line_that_leads_nowhere_is_given_up_at_once(self):
        gap = " " * 3900
        lines = (
            f"A -- {gap}x",
            f"A -- {'x ' * 1900}",
            f"subgraph{gap}[",
            f"subgraph a{gap}(",
            f"class a{gap}!",
            f"class a{',a' * 1900}!",
            f"A{gap}-->{' ' * 50}|x",
        )
        begun = time.monotonic()
        for line in lines:
            self.assertIsNone(diagrams.parse(f"flowchart LR\n{line}"), line[:20])
        diagrams.markdown([drawing("flowchart LR\n" + "\n" * 3900 + "class a" + " x" * 40)])
        self.assertLess(time.monotonic() - begun, 2)


class DrawTest(unittest.TestCase):
    def test_every_node_and_label_is_drawn(self):
        drawn = diagrams.draw(FLOW)
        self.assertTrue(drawn.startswith("<svg"))
        for wanted in ("Start", "Ready?", "Send it", "Mail", "Outside", "no", "yes"):
            self.assertIn(wanted, words(drawn))
        for wanted in ('class="node new"', 'class="node changed"', "<polygon points"):
            self.assertIn(wanted, drawn)

    def test_no_box_overlaps_another_and_a_frame_holds_only_its_own(self):
        for head in ("LR", "TD"):
            graph = diagrams.parse(FLOW.replace("TD", head))
            nodes, frames = diagrams._layout(graph, diagrams._ranks(graph))

            def overlap(a, b):
                return (a.at < b.at + b.long and b.at < a.at + a.long
                    and a.side < b.side + b.deep and b.side < a.side + a.deep)  # fmt: skip

            for name, one in nodes.items():
                self.assertFalse([n for n, other in nodes.items() if n != name and overlap(one, other)])
                self.assertEqual(overlap(one, frames[1]), name in "cd", (head, name))

    def test_words_in_a_label_stay_text(self):
        drawn = diagrams.draw('flowchart LR\n  a["<img src=x onerror=alert(1)>"] -->|"<b>"| b')
        self.assertNotIn("<img", drawn)
        self.assertNotIn("<b>", drawn)
        self.assertIn("<img src=x", words(drawn))

    def test_what_can_not_be_drawn_is_shown_as_its_text_with_a_note(self):
        drawn = diagrams.draw("pie\n  <script>")
        self.assertIn("can't be drawn", drawn)
        self.assertIn("&lt;script&gt;", drawn)
        self.assertNotIn("<script>", drawn)
        self.assertIn("No text yet", diagrams.draw(" \n"))


class InPlansTest(PlanCase):
    def test_a_made_ticket_holds_its_diagrams_as_blocks(self):
        text = 'flowchart LR\n  repo:::new --> b["Waits for: portal-9"]'
        name = self.plan(box("a", diagrams=[drawing(text)]))
        self.ask("make", id=name)
        made = self.tracker.get(plans.read(self.control, name)["boxes"][0]["ticket"])
        block = made.text.split("```mermaid\n")[1].split("\n```")[0]
        self.assertIn("### How", made.text)
        self.assertEqual(block, f"{text}\nclassDef new {diagrams.STYLES['new']}")
        self.assertIsNotNone(diagrams.parse(block))
        self.assertEqual((made.waits_for, named_repos(made.text, {"portal": "o/portal"})), ([], ("portal",)))

    def test_lines_outside_a_block_still_count(self):
        key = self.tracker.create("portal", "A", "```mermaid\nflowchart LR\n```\nWaits for: portal-9")
        ticket = self.tracker.get(key)
        self.assertEqual(ticket.waits_for, ["portal-9"])

    def test_a_save_keeps_the_persons_text_and_a_run_only_what_can_be_drawn(self):
        name = self.plan(box("a", diagrams=[drawing("not yet"), {"kind": "other", "text": "x"}]))
        self.save(name, plans.read(self.control, name)["boxes"], diagrams=[drawing(FLOW, "architecture")])
        saved = plans.read(self.control, name)
        self.assertEqual((saved["boxes"][0]["diagrams"], saved["diagrams"][0]["text"]), ([drawing("not yet")], FLOW))
        self.save(name, [box("a")])
        self.assertNotIn("diagrams", plans.read(self.control, name)["boxes"][0])
        sent = [drawing("not yet"), drawing(FLOW)]
        ticket = {"id": "a", "title": "A", "text": "New", "done": ["x"], "repo": "portal", "diagrams": sent}
        given = json.dumps({"tickets": [ticket], "diagrams": sent})
        found = plan_run.parse(given, saved, ["portal"])
        self.assertEqual((found["tickets"][0]["diagrams"], found["diagrams"]), ([drawing(FLOW)], [drawing(FLOW)]))
        self.assertNotIn("diagrams", plan_run.parse(given, saved, ["portal"], ["a"]))
        drafted = plan_run.parse_draft(
            json.dumps(answer(diagrams=sent, tickets=[ticket], links=[])), ["portal"]
        )  # fmt: skip
        self.assertEqual((drafted["diagrams"], drafted["boxes"][0]["diagrams"]), ([drawing(FLOW)], [drawing(FLOW)]))


if __name__ == "__main__":
    unittest.main()
