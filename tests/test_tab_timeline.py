import json
import tempfile
import unittest
from pathlib import Path

from factory import tab_timeline
from factory.board_tab import Source
from factory.store import events_path

NOW = 2_000_000


def event(minutes_ago, kind, key="A-1", **more):
    return {"at": NOW - minutes_ago * 60, "kind": kind, "key": key, "reason": "x", **more}


class TimelineTest(unittest.TestCase):
    def claims(self, *events):
        return tab_timeline._claims(list(events), NOW)

    def page(self, *events):
        with tempfile.TemporaryDirectory() as folder:
            path = events_path(folder)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("".join(json.dumps(e) + "\n" for e in events))
            page = tab_timeline.view(Source("", Path(folder), Path(folder), Path(folder)), NOW)
        return dict(zip((hours for hours, _ in tab_timeline.RANGES), page.split("<section")[1:], strict=True))

    def test_a_ticket_waits_for_its_person_until_something_answers(self):
        [one] = self.claims(
            event(100, "start"),
            event(90, "wake", ok=True, seconds=300),
            event(90, "flag", topic="waiting:x"),
            event(60, "prompt"),
            event(40, "wake", ok=False, seconds=600),
            event(30, "flag", topic="ready"),
        )
        spans = [(kind, (NOW - a) / 60, (NOW - b) / 60) for kind, a, b in one.waits + one.runs]
        self.assertEqual(spans, [("you", 90, 60), ("ready", 30, 0), ("work", 95, 90), ("failed", 50, 40)])

    def test_waiting_on_ci_is_apart_from_not_running(self):
        [one] = self.claims(
            event(100, "start"),
            event(99, "ci", running=False, whole=True),
            event(80, "wake", ok=True, seconds=900),
            event(78, "ci", running=True, whole=False),
            event(60, "wake", ok=True, seconds=300),
            event(50, "ci", running=False, whole=False),
            event(40, "flag", topic="ready"),
            event(35, "clear"),
            event(30, "ci", running=True, whole=False),
        )
        self.assertEqual(
            sorted((round((NOW - a) / 60), round((NOW - b) / 60), kind) for kind, a, b in one.spans())[::-1],
            [
                (100, 95, "idle"),
                (95, 80, "work"),
                (80, 78, "idle"),
                (78, 65, "ci"),
                (65, 60, "work"),
                (60, 50, "ci"),
                (50, 40, "idle"),
                (40, 35, "ready"),
                (35, 30, "idle"),
                (30, 0, "ci"),
            ],
        )

    def test_a_ticket_with_the_person_s_reviewers_is_not_running(self):
        [one] = self.claims(
            event(100, "start"),
            event(99, "ci", running=False, whole=True),
            event(90, "flag", topic="ready"),
            event(60, "takeback"),
            event(60, "clear"),
        )
        self.assertEqual(
            [(kind, round((NOW - a) / 60)) for kind, a, _ in one.spans()][-3:],
            [("idle", 100), ("idle", 60), ("ready", 90)],
        )

    def test_time_before_ci_was_recorded_is_not_split(self):
        [old] = self.claims(event(100, "start"), event(50, "retire"))
        self.assertEqual([kind for kind, _, _ in old.spans()], ["other"])
        [half] = self.claims(event(100, "start"), event(60, "ci", running=True, whole=False))
        self.assertEqual([kind for kind, _, _ in half.spans()], ["other", "ci"])

    def test_a_ticket_claimed_again_has_a_line_of_its_own(self):
        found = self.claims(event(100, "start"), event(80, "retire"), event(50, "start"))
        self.assertEqual([(NOW - one.end) / 60 for one in found], [80, 0])

    def test_each_range_has_only_what_happened_in_it(self):
        pages = self.page(
            event(26 * 60, "start"),
            event(25 * 60, "wake", ok=True, seconds=1800),
            event(20 * 60, "flag", topic="ready"),
            event(10 * 60, "retire"),
            event(40 * 60, "start", "A-2"),
            event(39 * 60, "retire", "A-2"),
        )
        self.assertNotIn("A-2", pages[24])
        self.assertIn("A-2", pages[72])
        self.assertIn("worked 30 min, ready for you 10 h 0 min", pages[72])
        self.assertNotIn("worked", pages[24])
        self.assertIn("Ready for Your Review <b>71%</b>", pages[24])
        self.assertIn("ready for you 2 h 0 min", pages[12])


if __name__ == "__main__":
    unittest.main()
