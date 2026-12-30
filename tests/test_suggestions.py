"""Suggested fixes: what is worth a ticket, how findings are grouped, and what hiding and a made ticket do."""

import html
import json
import re
import tempfile
import unittest
from pathlib import Path

from factory import environments, new_ticket, setup, suggestions, tab_fixes
from factory.board_input import parse
from factory.board_tab import Source
from factory.sample_environments import limits as sample_limits
from factory.sample_environments import made_up
from factory.store import (
    MERGED,
    MERGED_OPEN,
    Finished,
    environments_dir,
    save_cleanup,
    suggestions_path,
)
from factory.tracker import FileTracker, Scope

NOW = 100 * 86400
STEP = 600


def result(name, status="bad", kind="web", since=NOW - 3600, check="", **more):
    return {
        "environment": "Live",
        "check": check or name,
        "kind": kind,
        "name": name,
        "status": status,
        "detail": "No answer",
        "link": "https://live.example.com/health",
        "metrics": {},
        "since": since,
        "repo": "portal",
        **more,
    }


def looks(name, *statuses, values=(), step=STEP):
    """One look each `step`, the last of them now."""
    first = NOW - step * (len(statuses) - 1)
    return [
        (first + step * n, {f"Live|{name}|{name}": [status, {"CPU %": values[n]} if values else {}]})
        for n, status in enumerate(statuses)
    ]


def found(results, kept=(), limits=None):
    return suggestions.findings(results, list(kept), limits or {}, NOW)


class FindingTest(unittest.TestCase):
    def test_a_service_that_is_down_is_one_finding_and_goes_when_it_is_up(self):
        history = looks("Portal", "ok", "bad", "bad")
        [one] = found([result("Portal")], history)
        self.assertEqual((one.what, one.since, one.times), ("down", NOW - 3600, 1))
        self.assertEqual(found([result("Portal", "ok")], history), [])

    def test_one_that_keeps_coming_back_stays_while_it_is_up(self):
        [one] = found([result("Portal", "ok")], looks("Portal", "ok", "bad", "ok", "bad", "ok", "bad", "ok"))
        self.assertEqual((one.what, one.times), ("flapping", 3))
        self.assertEqual(found([result("Portal", "ok")], looks("Portal", "ok", "bad", "ok", "bad", "ok")), [])

    def test_a_look_that_could_not_tell_changes_nothing(self):
        [one] = found([result("Portal", "unknown")], looks("Portal", "ok", "bad", "unknown"))
        self.assertEqual(one.what, "down")

    def test_alarms_and_deployments(self):
        results = [
            result("errors", kind="aws-alarms"),
            result("search", "warn", kind="aws-stacks"),
            result("billing", "bad", kind="aws-stacks"),
            result("slow", "warn"),
        ]
        self.assertEqual({one.name: one.what for one in found(results)},
                         {"errors": "alarm", "search": "rolled", "billing": "failed"})  # fmt: skip

    def test_a_number_near_its_limit_for_a_while(self):
        limits = {"Live|CPU|CPU": {"bad_above": 90}}
        high = looks("CPU", *["ok"] * 6, values=[40, 60, 80, 81, 79, 82])
        [one] = found([result("CPU", "ok", "aws-metric")], high, limits)
        self.assertEqual((one.what, one.number.value), ("near", 82))
        briefly = looks("CPU", *["ok"] * 6, values=[40, 40, 40, 40, 40, 82])
        self.assertEqual(found([result("CPU", "ok", "aws-metric")], briefly, limits), [])

    def test_a_number_that_grows_towards_its_limit(self):
        limits = {"Live|Disk|Disk": {"bad_above": 90}}
        growing = looks("Disk", *["ok"] * 30, values=[40 + n for n in range(30)], step=3600)
        [one] = found([result("Disk", "ok", "aws-metric")], growing, limits)
        self.assertEqual(one.what, "growing")
        self.assertAlmostEqual(one.number.days_left, 21 / 24)
        daily = looks("Disk", *["ok"] * 30, values=[50 + n % 12 for n in range(30)], step=3600)
        self.assertEqual(found([result("Disk", "ok", "aws-metric")], daily, limits), [])

    def test_the_sample_data_shows_a_few(self):
        results, kept = made_up(NOW)
        said = [
            one.title for one in suggestions.group(suggestions.findings(results, kept, sample_limits(), kept[-1][0]))
        ]
        self.assertEqual(said, ["Live: portal-5xx-errors alarm is on", "Live: Errors a minute is over its limit",
                                "Test: search deployment rolled back"])  # fmt: skip


class HiddenTest(unittest.TestCase):
    def flapping(self, *falls):
        history = [
            (at + offset, {"Live|Portal|Portal": [status, {}]})
            for at in falls
            for offset, status in ((-60, "ok"), (0, "bad"), (60, "ok"))
        ]
        [one] = suggestions.findings([result("Portal", "ok")], history, {}, falls[-1] + 120)
        return one

    def test_a_fall_after_its_count_had_dropped_shows_a_flapping_one_again(self):
        hour = 3600
        falls = [NOW - 25 * hour, NOW - 23 * hour, NOW - 22 * hour]
        kept = {"hidden": {"Live|Portal|Portal": {"rank": 6, "at": NOW - 21 * hour, "times": 3, "close": 0}}}
        self.assertTrue(suggestions.is_hidden(self.flapping(*falls), kept))
        self.assertFalse(suggestions.is_hidden(self.flapping(*falls, NOW - 30 * 60), kept))

    def test_one_that_never_stopped_flapping_stays_hidden(self):
        falls = [NOW - 3600 * n for n in (26, 25, 24, 23, 22)]
        kept = {"hidden": {"Live|Portal|Portal": {"rank": 6, "at": NOW - 21 * 3600, "times": 6, "close": 0}}}
        self.assertTrue(suggestions.is_hidden(self.flapping(*falls, NOW - 3 * 3600), kept))

    def test_growth_that_stopped_and_came_back_is_shown_again(self):
        limits = {"Live|Disk|Disk": {"bad_above": 90}}

        def disk(values):
            history = looks("Disk", *["ok"] * len(values), values=values, step=3600)
            return suggestions.findings([result("Disk", "ok", "aws-metric")], history, limits, NOW)

        rising = [20 + n for n in range(30)]
        [one] = disk(rising)
        kept = {"hidden": {one.thing: {"rank": one.rank, "at": NOW - 3600, "times": 0, "close": one.number.close}}}
        self.assertTrue(suggestions.is_hidden(one, kept))
        stalled = rising + [49] * 60
        self.assertEqual(disk(stalled), [])
        again = stalled + [49 + n * 25 / 60 for n in range(1, 61)]
        [back] = disk(again)
        self.assertEqual(back.what, "growing")
        kept["hidden"][one.thing] |= {"at": NOW - (len(again) - len(rising)) * 3600, "close": back.number.close}
        self.assertFalse(suggestions.is_hidden(back, kept))


class GroupTest(unittest.TestCase):
    def test_alarms_that_began_together_are_one_and_the_most_urgent_is_first(self):
        alarms = [
            result("errors", kind="aws-alarms", since=NOW - 3600),
            result("queue", kind="aws-alarms", since=NOW - 3400),
            result("old", kind="aws-alarms", since=NOW - 86400),
            result("search", "warn", kind="aws-stacks"),
            result("Portal"),
        ]
        self.assertEqual(
            [one.title for one in suggestions.group(found(alarms))],
            [
                "Live: Portal is down",
                "Live: 2 in CloudWatch Alarms are on",
                "Live: old alarm is on",
                "Live: search deployment rolled back",
            ],
        )


class KeptTest(unittest.TestCase):
    """With a config, a look on disk and a tracker, as the page and the supervisor have them."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        self.config = self.dir / "factory.toml"
        web = {"kind": "web", "name": "Portal", "url": "http://127.0.0.1:9/", "repo": "portal"}
        self.config.write_text(
            setup.toml({
                "supervisor": {"state_dir": str(self.dir), "control_dir": str(self.dir)},
                "environments": {"list": [{"name": "Live", "checks": [web]}]},
            })
        )
        tracker = self.dir / "tracker.json"
        tracker.write_text(json.dumps({"tickets": {}}))
        self.tracker = FileTracker(tracker)
        self.scope = Scope("mine", "alex", frozenset({"SIM"}), frozenset({"portal"}))
        self.at = NOW

    def look(self):
        """A real look at an address that doesn't answer."""
        self.at += STEP
        environments.look(str(self.config), now=self.at)

    def page(self):
        return tab_fixes.view(Source(str(self.config), self.dir, self.dir, self.dir), self.at)

    def shown(self):
        shown = self.page().partition('<div class="put-away"')
        return [re.findall('<h3><bdi data-md-inline="(.*?)">', part) for part in (shown[0], shown[2])]

    def test_hidden_stays_hidden_until_it_comes_back(self):
        self.look()
        self.assertEqual(self.shown(), [["Live: Portal is down"], []])
        suggestions.command(str(self.config), {"do": "hide", "things": ["Live|Portal|Portal"]}, now=self.at)
        self.look()
        self.assertEqual(self.shown(), [[], ["Live: Portal is down"]])
        kept = json.loads(suggestions_path(self.dir).read_text())
        [one] = suggestions.findings(*suggestions.gather(str(self.config), self.at)[:3], self.at)
        self.assertTrue(suggestions.is_hidden(one, kept))
        kept["hidden"][one.thing]["rank"] -= 1
        self.assertFalse(suggestions.is_hidden(one, kept), "worse")
        kept["hidden"][one.thing] |= {"rank": one.rank, "at": one.since - 1}
        self.assertFalse(suggestions.is_hidden(one, kept), "began again after it was hidden")
        suggestions.command(str(self.config), {"do": "show", "things": [one.thing]})
        self.assertEqual(self.shown(), [["Live: Portal is down"], []])

    def test_hiding_what_is_gone_says_so(self):
        with self.assertRaises(SystemExit):
            suggestions.command(str(self.config), {"do": "hide", "things": ["Live|Portal|Portal"]}, now=NOW)

    def test_its_ticket_is_one_the_factory_takes_and_keeps_it_away_while_open(self):
        self.look()
        ticket = json.loads(html.unescape(re.search('data-ticket="(.*?)"', self.page())[1]))
        fields = ticket["fields"]
        self.assertIn("No answer", fields["what"])
        self.assertIn("http://127.0.0.1:9/", fields["what"])
        self.assertEqual(fields["done"], "Environment Health shows Portal in Live as OK.")
        asked = {"title": fields["title"], "repo": fields["repo"], "text": f"{fields['what']}\n\n{fields['done']}"}
        new_ticket.make(
            asked, self.tracker, self.scope, lambda key: None,
            lambda key: suggestions.made(self.dir, self.tracker, ticket["things"], key),
        )  # fmt: skip
        self.assertTrue(self.scope.admits(self.tracker.get("SIM-1")))
        self.assertIn("<b>Ticket:</b>", self.page())
        self.assertNotIn("data-ticket", self.page())

        suggestions.settle(self.dir, self.tracker, self.at)
        self.assertIn("<b>Ticket:</b>", self.page())
        merged = Finished(key="SIM-1", url="", title="", at=self.at, reason=MERGED_OPEN, repos=[], mrs={})
        save_cleanup(self.dir, merged)
        self.assertNotIn("data-ticket", self.page(), "merged, and still open")
        save_cleanup(self.dir, {**merged, "reason": MERGED})
        self.assertIn("data-ticket", self.page())
        save_cleanup(self.dir, merged)
        data = json.loads((self.dir / "tracker.json").read_text())
        data["tickets"]["SIM-1"]["closed"] = True
        (self.dir / "tracker.json").write_text(json.dumps(data))
        suggestions.settle(self.dir, self.tracker, self.at + suggestions.SETTLE_SECONDS)
        self.assertIn("data-ticket", self.page())

    def test_sample_data_is_marked_and_makes_no_ticket(self):
        self.config.write_text(setup.toml({"supervisor": {"state_dir": str(self.dir), "control_dir": str(self.dir)}}))
        page = self.page()
        self.assertIn("Sample Data", page)
        self.assertIn("alarm is on", page)
        self.assertNotIn("<button", page)
        self.assertFalse(environments_dir(self.dir).exists())

    def test_the_board_sends_hiding_as_one_command(self):
        line = 'suggest {"do": "hide", "things": []}'
        self.assertEqual(parse(line), ["suggest", line.partition(" ")[2]])


if __name__ == "__main__":
    unittest.main()
