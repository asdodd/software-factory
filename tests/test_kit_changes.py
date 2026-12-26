import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from factory import kit_changes, metrics, recurring, tab_performance
from factory.board_tab import Source
from factory.board_views import recurring_html
from factory.store import events_path, read_events

NOW = 2_000_000_000
HOUR, DAY = 3600, 86400


class CompareTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name)
        self.events = []

    def add(self, at, kind, key, **more):
        self.events.append({"at": at, "kind": kind, "key": key, **more})
        path = events_path(self.state)
        path.write_text("".join(json.dumps(e) + "\n" for e in sorted(self.events, key=lambda e: e["at"])))

    def change(self, ago=20 * DAY):
        self.add(NOW - ago, "kit_change", "-", commit="abc123", changes=["abc123 Shorter review"])

    def tickets(self, name, at, many, failed=0, reviews=1, corrections=0, hours=2):
        for n in range(many):
            key = f"{name}-{n}"
            self.add(at, "start", key)
            for _ in range(failed):
                self.add(at + 1, "wake", key, ok=False, role="work")
            for _ in range(reviews):
                self.add(at + 2, "wake", key, ok=True, role="review")
            for _ in range(corrections):
                self.add(at + 3, "correction", key)
            self.add(at + hours * HOUR, "flag", key, topic="ready")

    def page(self):
        return tab_performance.view(Source("", self.state, self.state, self.state), NOW)

    def suggested(self):
        kit_changes.suggest(self.state, NOW)
        return recurring.items(self.state)

    def test_the_board_compares_the_four_measures_before_and_after(self):
        self.change()
        self.tickets("old", NOW - 25 * DAY, 5, failed=2, reviews=3, corrections=1, hours=4)
        self.tickets("new", NOW - 18 * DAY, 6)
        page = self.page()
        self.assertIn("<th>Before (5)</th><th>After (6)</th>", page)
        for row in (
            ("Failed Runs", "2.0", "0.0"),
            ("Second Reviews", "2.0", "0.0"),
            ("Corrections by a Person", "1.0", "0.0"),
            ("Time to a Ready MR", "240 min", "120 min"),
        ):
            self.assertIn("<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>", page)
        self.assertEqual(self.suggested(), [])

    def test_a_ticket_part_way_at_the_change_counts_on_neither_side(self):
        self.change()
        self.tickets("part", NOW - 20 * DAY - HOUR, 5)
        [one] = kit_changes.verdicts(self.state, NOW)
        self.assertEqual((one.before.tickets, one.after.tickets), (0, 0))

    def test_too_few_tickets_on_either_side_is_said_and_not_judged(self):
        self.change()
        self.tickets("old", NOW - 25 * DAY, 4)
        self.tickets("new", NOW - 18 * DAY, 6, failed=3)
        self.assertIn("Too few tickets to judge: 4 before and 6 after", self.page())
        self.assertNotIn("Nothing got better", self.page())
        self.assertEqual(self.suggested(), [])

    def test_nothing_better_is_suggested_once_for_a_person_to_decide(self):
        self.change()
        self.tickets("old", NOW - 25 * DAY, 5)
        self.tickets("new", NOW - 18 * DAY, 5, failed=1)
        [item] = self.suggested()
        self.assertEqual((item["title"], item["state"]), ("Take back abc123 Shorter review", "new"))
        self.assertIn("- Failed Runs: 0.0 before, 1.0 after", item["plan"])
        self.assertIn("From Performance", recurring_html([], [item], {}, set(), frozenset(), NOW))
        recurring.write_item(self.state, {**item, "state": "dismissed"})
        self.assertEqual([one["state"] for one in self.suggested()], ["dismissed"])

    def test_no_suggestion_while_tickets_are_still_counted(self):
        self.change(10 * DAY)
        self.tickets("old", NOW - 15 * DAY, 5)
        self.tickets("new", NOW - 8 * DAY, 5)
        self.assertIn("Nothing got better. Still counting until", self.page())
        self.assertEqual(self.suggested(), [])

    def test_a_change_is_no_ticket_in_the_metrics(self):
        self.change()
        self.assertEqual(metrics.tally(read_events(self.state, 0)), {})


class RecordTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.kit, self.state = Path(self.tmp.name, "kit"), Path(self.tmp.name, "state")
        self.kit.mkdir()
        self.state.mkdir()
        self.git("init", "-q", "-b", "main")
        self.commit("README.md", "Start")

    def git(self, *args):
        who = ("-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false")
        subprocess.run(["git", "-C", str(self.kit), *who, *args], check=True, capture_output=True)

    def commit(self, name, title):
        path = self.kit / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(title)
        self.git("add", ".")
        self.git("commit", "-qm", title)

    def logged(self):
        kit_changes.record(self.state, self.kit)
        return [e["changes"] for e in read_events(self.state, 0)]

    def test_merged_changes_to_skills_and_models_are_logged_once(self):
        self.assertFalse(events_path(self.state).exists())
        self.assertEqual(self.logged(), [])
        self.git("checkout", "-qb", "work")
        self.commit(".claude/skills/review/SKILL.md", "draft")
        self.git("checkout", "-q", "main")
        self.git("merge", "--no-ff", "work", "-m", "Merge pull request #1", "-m", "Shorter review")
        self.commit("README.md", "Words")
        self.commit("docs/models.md", "New review model")
        [changes] = self.logged()
        self.assertEqual([one.split(" ", 1)[1] for one in changes], ["Shorter review", "New review model"])
        self.assertEqual(len(self.logged()), 1)

    def test_a_kit_that_git_cannot_read_is_passed_over(self):
        kit_changes.record(self.state, self.state)
        self.assertFalse(Path(self.state, "kit-head").exists())

    def test_a_remembered_commit_that_is_gone_is_replaced(self):
        Path(self.state, "kit-head").write_text("0" * 40)
        self.assertEqual(self.logged(), [])
        self.assertEqual(self.logged(), [])
        self.commit("AGENTS.md", "A rule")
        self.assertEqual(len(self.logged()), 1)


if __name__ == "__main__":
    unittest.main()
