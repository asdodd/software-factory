import json
import unittest

from factory import recurring, trouble
from factory.board_views import recurring_html
from factory.store import events_path, log_event
from tests.test_recurring import RecurringCase

NOW = 2_000_000_000
HOUR, DAY = 3600, 86400


class NoticeTest(RecurringCase):
    def log(self, ago, kind, key, **more):
        path = events_path(self.state)
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a") as f:
            f.write(json.dumps({"at": NOW - ago, "kind": kind, "key": key, **more}) + "\n")

    def fails(self, key, *ago):
        self.log(max(ago) + 60, "start", key)
        for one in ago:
            self.log(one, "wake", key, ok=False, error="exit 3")
        self.log(min(ago), "flag", key, topic="ready")

    def suggested(self):
        trouble.notice(self.state, NOW)
        return {one["trouble"]: one for one in recurring.items(self.state) if one["state"] == "new"}

    def do(self, what, item, **more):
        return self.sv.recurring.command({"do": what, "item": item["id"], **more})

    def test_each_kind_of_trouble_is_suggested_with_its_tickets(self):
        self.fails("portal-1", 5 * HOUR, 4 * HOUR)
        self.fails("portal-2", 3 * HOUR, 2 * HOUR)
        self.log(3 * DAY, "start", "portal-3")
        self.log(HOUR, "start", "portal-4")
        for n in range(8):
            self.log(HOUR - n, "wake", "portal-4", ok=True, major=n < 2)
        found = self.suggested()
        self.assertEqual(set(found), {"failed", "still", "repeated", "review"})
        self.assertEqual(sorted(found["failed"]["tickets"]), ["portal-1", "portal-2"])
        self.assertIn("- portal-1: 2 runs failed, the last with: exit 3", found["failed"]["plan"])
        self.assertIn("- portal-3: Nothing has happened for 3 days", found["still"]["plan"])
        self.assertIn("- portal-4: It took 8 runs", found["repeated"]["plan"])
        self.assertIn("- portal-4: A review asked for changes 2 times", found["review"]["plan"])
        page = recurring_html([], list(found.values()), {}, set(), frozenset(), NOW)
        self.assertIn("From Rough Tickets", page)

    def test_a_ticket_that_waits_on_a_person_or_is_stopped_is_not_sitting_still(self):
        for key, last in (("portal-1", "flag"), ("portal-2", "stop"), ("portal-3", "retire")):
            self.log(4 * DAY, "start", key)
            self.log(3 * DAY, last, key, topic="waiting:an answer")
        self.assertEqual(self.suggested(), {})

    def test_looking_again_adds_nothing_and_keeps_a_reworded_plan(self):
        self.fails("portal-1", 5 * HOUR, 4 * HOUR)
        first = self.suggested()["failed"]
        self.do("reword", first, title="Mine", plan="My own plan.")
        self.fails("portal-2", 3 * HOUR, 2 * HOUR)
        again = self.suggested()["failed"]
        self.assertEqual((again["id"], again["title"], again["plan"]), (first["id"], "Mine", "My own plan."))
        self.assertEqual(sorted(again["tickets"]), ["portal-1", "portal-2"])
        self.assertEqual(len(recurring.items(self.state)), 1)

    def test_a_dismissed_one_comes_back_only_when_it_happens_again(self):
        self.fails("portal-1", 5 * HOUR, 4 * HOUR)
        self.assertIn("comes back only if it happens again", self.do("dismiss", self.suggested()["failed"]))
        self.assertEqual(self.suggested(), {})
        self.log(HOUR, "start", "portal-2")
        self.assertEqual(self.suggested(), {})
        self.fails("portal-1", 5 * HOUR, 4 * HOUR, 60)
        self.assertEqual(list(self.suggested()["failed"]["tickets"]), ["portal-1"])

    def test_a_dismissed_many_runs_one_comes_back_with_the_next_run(self):
        self.log(2 * HOUR, "start", "portal-1")
        for n in range(8):
            self.log(HOUR - n, "wake", "portal-1", ok=True)
        self.do("dismiss", self.suggested()["repeated"])
        self.assertEqual(self.suggested(), {})
        self.log(60, "wake", "portal-1", ok=True)
        self.assertIn("It took 9 runs", self.suggested()["repeated"]["plan"])

    def test_a_ticket_is_made_from_it(self):
        self.fails("portal-1", 5 * HOUR, 4 * HOUR)
        said = self.do("ticket", self.suggested()["failed"], **{"as": "mr"})
        self.assertIn("Made portal-1", said)
        self.assertIn("- portal-1: 2 runs failed", self.data()["tickets"]["portal-1"]["text"])
        self.assertEqual(self.suggested(), {})

    def test_a_pass_of_the_supervisor_looks(self):
        for kind in ("start", "restart"):
            log_event(self.state, kind, "portal-1")
        self.sv.reconcile()
        self.assertEqual([one["trouble"] for one in recurring.items(self.state)], ["failed"])


if __name__ == "__main__":
    unittest.main()
