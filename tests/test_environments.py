"""The checks of environments, against a stand-in for the `aws` program and a small web server."""

import html
import json
import re
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from unittest import mock

from factory import (
    environments,
    monitoring,
    probe_any,
    probe_aws,
    sample_environments,
    setup,
    tab_environment_settings,
    tab_environments,
    tab_settings,
)
from factory.board_tab import Source
from factory.local_server import LocalServer
from factory.probing import Check, Unknown, judge, probes

FAKE = """import json, pathlib, sys
folder = pathlib.Path(sys.argv[1]); words = sys.argv[2:]
with open(folder / "asked", "a") as log: log.write(json.dumps(words) + "\\n")
answers = json.loads((folder / "answers.json").read_text())
answer = answers.get(words[1], {})
if "--bucket" in words: answer = answers.get("by_bucket", {}).get(words[words.index("--bucket") + 1]) or answer
sys.exit(answer) if isinstance(answer, str) else print(json.dumps(answer))
"""


def at(hours_ago):
    return time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(time.time() - hours_ago * 3600))


class AwsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        (self.dir / "fake.py").write_text(FAKE)

    def look(self, probe, answers, **settings):
        (self.dir / "answers.json").write_text(json.dumps(answers))
        aws = [sys.executable, str(self.dir / "fake.py"), str(self.dir)]
        found = probe(Check("Test", "k", "Mine", {"aws": aws, "region": "eu-west-1", "profile": "ro", **settings}))
        return {one.name: one for one in found}

    def asked(self):
        return [json.loads(line) for line in (self.dir / "asked").read_text().splitlines()]

    def states(self, *args, **settings):
        return {name: one.status for name, one in self.look(*args, **settings).items()}

    def test_every_call_names_the_place_and_only_reads(self):
        for probe in probe_aws.PROBES.values():
            with self.subTest(probe.__name__):
                answers = {"describe-db-instances": {"DBInstances": []}}
                with self.assertRaises((Unknown, KeyError)):
                    self.look(probe, answers, cluster="c", namespace="n", metric="m", buckets=[])
        for words in self.asked():
            self.assertRegex(words[1], r"^(describe|get|list|head)-")
            self.assertEqual(words[words.index("--region") + 1], "eu-west-1")
            self.assertEqual(words[words.index("--profile") + 1], "ro")

    def test_alarms(self):
        alarms = [
            {"AlarmName": name, "StateValue": state}
            for name, state in (("a-1", "OK"), ("a-2", "ALARM"), ("a-3", "INSUFFICIENT_DATA"), ("b-1", "ALARM"))
        ]
        said = {"describe-alarms": {"MetricAlarms": alarms[:2], "CompositeAlarms": alarms[2:]}}
        self.assertEqual(
            self.states(probe_aws.alarms, said, match="a-*"), {"a-1": "ok", "a-2": "bad", "a-3": "unknown"}
        )
        with self.assertRaisesRegex(Unknown, "no alarm matches"):
            self.look(probe_aws.alarms, said, match="c-*")

    def test_a_metric_is_judged_by_its_newest_value(self):
        points = [{"Timestamp": at(0), "Average": 91.0}, {"Timestamp": at(1), "Average": 5.0}]
        given = {"namespace": "AWS/EC2", "metric": "CPUUtilization", "unit": "%", "dimensions": {"InstanceId": "i-1"}}
        said = {"get-metric-statistics": {"Datapoints": points}}
        found = self.look(probe_aws.metric, said, **given, warn_above=70, bad_above=90)["Mine"]
        self.assertEqual((found.status, found.metrics), ("bad", {"CPUUtilization %": 91.0}))
        self.assertIn("Name=InstanceId,Value=i-1", self.asked()[-1])
        ranked = {"get-metric-statistics": {"Datapoints": [{"Timestamp": at(0), "ExtendedStatistics": {"p95": 7}}]}}
        self.assertEqual(
            self.look(probe_aws.metric, ranked, **given, statistic="p95")["Mine"].metrics, {"CPUUtilization %": 7.0}
        )
        with self.assertRaisesRegex(Unknown, "no data in the last 15 minutes"):
            self.look(probe_aws.metric, {}, **given)
        self.assertEqual(self.look(probe_aws.metric, {}, **given, empty=0)["Mine"].metrics, {"CPUUtilization %": 0.0})

    def test_stacks(self):
        wanted = {
            "UPDATE_COMPLETE": "ok",
            "UPDATE_IN_PROGRESS": "ok",
            "UPDATE_ROLLBACK_COMPLETE": "warn",
            "ROLLBACK_COMPLETE": "bad",
            "UPDATE_ROLLBACK_FAILED": "bad",
            "CREATE_FAILED": "bad",
        }
        stacks = [{"StackName": s, "StackId": "x", "StackStatus": s} for s in wanted]
        self.assertEqual(self.states(probe_aws.stacks, {"describe-stacks": {"Stacks": stacks}}), wanted)

    def test_instances(self):
        def one(name, state, tags=()):
            return {"InstanceId": name, "State": {"Name": state}, "Tags": [{"Key": "Name", "Value": t} for t in tags]}

        listed = [
            one("i-1", "running", ["web"]),
            one("i-2", "running"),
            one("i-3", "stopped"),
            one("i-4", "terminated"),
        ]
        fine, broken = {"Status": "ok"}, {"Status": "impaired"}
        health = [
            {"InstanceId": "i-1", "SystemStatus": fine, "InstanceStatus": fine},
            {"InstanceId": "i-2", "SystemStatus": fine, "InstanceStatus": broken},
        ]
        said = {
            "describe-instances": {"Reservations": [{"Instances": listed}]},
            "describe-instance-status": {"InstanceStatuses": health},
        }
        self.assertEqual(self.states(probe_aws.instances, said), {"web": "ok", "i-2": "bad", "i-3": "bad"})
        self.assertEqual(self.states(probe_aws.instances, said, expect="stopped", match="i-3"), {"i-3": "ok"})

    def test_buckets(self):
        files = [{"Key": "a", "LastModified": at(30)}, {"Key": "b", "LastModified": at(2)}]
        said = {"list-objects-v2": {"Contents": files}}
        given = {"buckets": ["logs"]}
        self.assertEqual(self.states(probe_aws.buckets, said, **given), {"logs": "ok"})
        self.assertEqual(self.states(probe_aws.buckets, said, **given, max_age_hours=3), {"logs": "ok"})
        self.assertEqual(self.states(probe_aws.buckets, said, **given, max_age_hours=1), {"logs": "bad"})
        self.assertEqual(self.states(probe_aws.buckets, {}, **given, max_age_hours=1), {"logs": "bad"})
        denied = {"by_bucket": {"mine": "", "other": "AccessDenied"}}
        self.assertEqual(
            self.states(probe_aws.buckets, denied, buckets=["mine", "other"]), {"mine": "ok", "other": "unknown"}
        )
        many = {"list-objects-v2": {**said["list-objects-v2"], "NextToken": "x"}}
        found = self.look(probe_aws.buckets, many, **given, max_age_hours=1)["logs"]
        self.assertEqual(found.status, "unknown")
        self.assertIn("longer prefix", found.detail)

    def test_services_and_databases(self):
        tasks = [{"serviceName": f"{runs}of2", "runningCount": runs, "desiredCount": 2} for runs in range(3)]
        said = {"list-services": {"serviceArns": ["x"]}, "describe-services": {"services": tasks}}
        self.assertEqual(
            self.states(probe_aws.services, said, cluster="c"), {"0of2": "bad", "1of2": "warn", "2of2": "ok"}
        )
        wanted = {"available": "ok", "backing-up": "warn", "storage-full": "bad", "incompatible-network": "bad"}
        bases = [{"DBInstanceIdentifier": s, "DBInstanceStatus": s} for s in wanted]
        self.assertEqual(self.states(probe_aws.databases, {"describe-db-instances": {"DBInstances": bases}}), wanted)

    def test_what_aws_refuses_is_said_and_is_not_a_problem_of_the_environment(self):
        with self.assertRaisesRegex(Unknown, "ExpiredToken"):
            self.look(probe_aws.alarms, {"describe-alarms": "ExpiredToken: sign in again"})
        with self.assertRaisesRegex(Unknown, "there is no no-such-aws program"):
            probe_aws.alarms(Check("Test", "k", "Mine", {"aws": "no-such-aws"}))


class AnyTest(unittest.TestCase):
    def test_limits(self):
        for value, wanted in ((95, "bad"), (80, "warn"), (50, "ok"), (4, "bad")):
            with self.subTest(value):
                self.assertEqual(judge(value, {"warn_above": 70, "bad_above": 90, "bad_below": 5}), wanted)

    def test_an_address(self):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200 if self.path == "/health" else 503)
                self.end_headers()
                self.wfile.write(b"all good" if self.path == "/health" else b"closed for repairs")

            def log_message(self, *_):
                pass

        server = LocalServer(("127.0.0.1", 0), Handler)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        root = f"http://127.0.0.1:{server.server_port}"
        for path, more, status in (
            ("/health", {"contains": "good"}, "ok"),
            ("/health", {"contains": "bad"}, "bad"),
            ("/other", {}, "bad"),
            ("/other", {"status": 503}, "ok"),
            ("/other", {"status": 503, "contains": "repairs"}, "ok"),
        ):
            with self.subTest(path=path, **more):
                [one] = probe_any.web(Check("Test", "web", "W", {"url": root + path, **more}))
                self.assertEqual(one.status, status)
                self.assertIn("Answer ms", one.metrics)
        with self.assertRaises(Unknown):
            probe_any.web(Check("Test", "web", "W", {"url": "file:///etc/hosts"}))

    def test_a_command_of_your_own(self):
        def run(code):
            return probe_any.command(Check("Test", "command", "Mine", {"command": [sys.executable, "-c", code]}))

        [one] = run("import json; print(json.dumps([{'name': 'q', 'status': 'warn', 'metrics': {'Jobs': 3}}]))")
        self.assertEqual((one.name, one.status, one.metrics), ("q", "warn", {"Jobs": 3.0}))
        self.assertEqual([(r.status, r.detail) for r in run("print('fine')")], [("ok", "fine")])
        self.assertEqual([(r.status, r.detail) for r in run("import sys; sys.exit('broke')")], [("bad", "broke")])
        with self.assertRaises(Unknown):
            run('print(\'[{"status": "great"}]\')')


class LookTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.config = self.dir / "factory.toml"
        self.flag = self.dir / "broken"
        code = f"import pathlib, sys; sys.exit('down <b>' if pathlib.Path({str(self.flag)!r}).exists() else 0)"
        checks = [{"kind": "command", "name": "Up", "command": [sys.executable, "-c", code]}, {"kind": "typo"}]
        self.write({"every_minutes": 5, "keep_days": 2, "list": [{"name": "Ops", "checks": checks}]})

    def write(self, wanted):
        self.config.write_text(setup.toml({"supervisor": {"state_dir": str(self.dir)}, "environments": wanted}))

    def page(self, now):
        return tab_environments.view(Source(str(self.config), self.dir, self.dir, self.dir), now)

    def test_it_remembers_since_when_and_drops_old_days(self):
        day = 86400
        first = environments.look(str(self.config), now=10 * day)
        self.assertEqual([(one["name"], one["status"]) for one in first], [("Up", "ok"), ("typo", "unknown")])
        self.assertIn("There is no kind 'typo'. There are: ", first[1]["detail"])
        self.assertEqual(environments.look(str(self.config), now=11 * day)[0]["since"], 10 * day)
        self.flag.touch()
        self.assertEqual(environments.look(str(self.config), now=12 * day)[0]["since"], 12 * day)
        self.assertEqual([at for at, _ in environments.history(self.dir, 0, 13 * day)], [11 * day, 12 * day])
        page = self.page(12 * day + 600)
        self.assertIn("1 Problem, 1 Can't Tell", page)
        self.assertIn("down &lt;b&gt;", page)
        self.assertIn("Checked 10 min ago", page)

    def aws(self, answers):
        (self.dir / "fake.py").write_text(FAKE)
        (self.dir / "answers.json").write_text(json.dumps(answers))
        return [sys.executable, str(self.dir / "fake.py"), str(self.dir)]

    def looked(self, check, now):
        self.write({"list": [{"name": "Ops", "checks": [check]}]})
        return [(one["name"], one["status"], one["since"]) for one in environments.look(str(self.config), now=now)]

    def test_since_outlives_a_look_that_was_refused(self):
        alarm = {"describe-alarms": {"MetricAlarms": [{"AlarmName": "a", "StateValue": "ALARM"}]}}
        for answers, now, wanted in (
            (alarm, 1000, [("a", "bad", 1000)]),
            ({"describe-alarms": "Throttling"}, 1300, [("aws-alarms", "unknown", 1300)]),
            (alarm, 1600, [("a", "bad", 1000)]),
        ):
            with self.subTest(now):
                self.assertEqual(self.looked({"kind": "aws-alarms", "aws": self.aws(answers)}, now), wanted)

    def test_machines_with_one_name_are_told_apart(self):
        tags = [{"Key": "Name", "Value": "web"}]
        both = [
            {"InstanceId": i, "State": {"Name": s}, "Tags": tags} for i, s in (("i-1", "stopped"), ("i-2", "pending"))
        ]
        aws = self.aws({"describe-instances": {"Reservations": [{"Instances": both}]}})
        wanted = [("web i-1", "bad", 1000), ("web i-2", "warn", 1000)]
        self.assertEqual(self.looked({"kind": "aws-instances", "aws": aws}, 1000), wanted)
        self.assertEqual(self.looked({"kind": "aws-instances", "aws": aws}, 1300), wanted)

    def test_things_a_command_gives_one_name_are_told_apart(self):
        code = 'print(\'[{"name": "q", "status": "ok"}, {"name": "q", "status": "bad"}]\')'
        found = self.looked({"kind": "command", "command": [sys.executable, "-c", code]}, 1000)
        self.assertEqual(found, [("q", "ok", 1000), ("q (2)", "bad", 1000)])

    def test_a_number_that_is_none_is_left_out(self):
        code = 'print(\'[{"status": "ok", "metrics": {"x": NaN, "y": 2}}]\')'
        self.write(
            {"list": [{"name": "Ops", "checks": [{"kind": "command", "command": [sys.executable, "-c", code]}]}]}
        )
        self.assertEqual(environments.look(str(self.config), now=1000)[0]["metrics"], {"y": 2.0})

    def test_the_note_says_ago_from_the_first_minute_it_counts(self):
        environments.look(str(self.config), now=1000)
        self.assertIn("Checked just now, every", self.page(1020))
        self.assertIn("Checked 1 min ago, every", self.page(1045))

    def test_settings_that_can_not_be_read_are_said_on_the_page(self):
        check = {"kind": "web", "url": "http://127.0.0.1"}
        for wanted, said in (
            ({"list": {"name": "T"}}, "[[environments.list]]"),
            ({"list": [{"name": "T", "checks": check}]}, "[[environments.list.checks]]"),
            ({"list": [{"name": "T", "defaults": "x", "checks": [check]}]}, "defaults"),
            ({"every_minutes": "often", "list": [{"name": "T", "checks": [check]}]}, "every_minutes"),
            ({"every_minutes": 0, "list": [{"name": "T", "checks": [check]}]}, "every_minutes"),
        ):
            with self.subTest(said):
                self.write(wanted)
                self.assertIn(said, self.page(1000))
                with self.assertRaisesRegex(SystemExit, said.replace("[", r"\[")):
                    environments.command(str(self.config))

    def test_a_look_starts_only_when_one_is_due_or_asked_for(self):
        with mock.patch("subprocess.Popen") as started:
            self.assertTrue(environments.tend(str(self.config), now=1000))
        environments.look(str(self.config), now=1000)
        with mock.patch("subprocess.Popen") as again:
            self.assertFalse(environments.tend(str(self.config), now=1200))
            self.assertTrue(environments.tend(str(self.config), now=1200, asked=True))
            self.assertTrue(environments.tend(str(self.config), now=1300))
            self.write({})
            self.assertFalse(environments.tend(str(self.config), now=9999))
        self.assertEqual((started.call_count, again.call_count), (1, 2))

    def test_without_any_the_page_is_a_sample_that_says_so(self):
        self.write({})
        now = 100 * 86400
        page = self.page(now)
        self.assertIn("Everything here is made up", page)
        for part in ('class="cards"', "What Changed", "data-chart=", "<table>"):
            self.assertIn(part, page)
        results, looks = sample_environments.made_up(now)
        for one in results:
            name = f"{one['environment']}|{one['check']}|{one['name']}"
            with self.subTest(name):
                self.assertEqual(looks[-1][1][name], [one["status"], one["metrics"]])
        self.assertLessEqual({one["kind"] for one in results}, set(probes()))
        for _, of in looks:
            for name, (status, metrics) in of.items():
                limits = sample_environments.limits()[name]
                for value in metrics.values() if limits else ():
                    self.assertEqual(judge(value, limits), status, (name, value))

    def test_environment_settings_shows_how_to_add_one_and_that_works(self):
        self.config.write_text("")
        source = Source(str(self.config), self.dir, self.dir, self.dir)
        self.assertIn(html.escape(environments.SAMPLE), tab_environment_settings.view(source, 0))
        self.assertNotIn("Environments to Watch", tab_settings.view(source, 0))
        self.config.write_text(environments.SAMPLE)
        found = environments.checks(environments.load_config(self.config))
        self.assertEqual([(c.kind, c.settings["profile"]) for c in found], [("aws-alarms", "test"), ("web", "test")])
        page = tab_environment_settings.view(source, 0)
        self.assertIn('data-was="Test"', page)
        self.assertIn("Portal answers", page)
        self.assertIn('data-field="environments.every_minutes"', page)
        self.assertNotIn('data-name="environments.every_minutes"', tab_settings.view(source, 0))


class MonitoringTest(unittest.TestCase):
    NOW = 100 * 86400

    def looks(self, *statuses, name="Live|Alarms|errors", **numbers):
        """One look every ten minutes, the last of them now."""
        first = self.NOW - 600 * (len(statuses) - 1)
        return [(first + 600 * n, {name: [status, dict(numbers)]}) for n, status in enumerate(statuses)]

    def test_what_changed_passes_over_looks_that_could_not_tell(self):
        errors = [{"environment": "Live", "check": "Alarms", "name": "errors"}]
        page = monitoring.changes(errors, self.looks("ok", "bad", "unknown", "bad", "ok"), self.NOW)
        self.assertEqual(re.findall(r"was ([\w ]+)<", page), ["Problem for 30 min", "OK"])
        self.assertIn("Nothing did.", monitoring.changes(errors, self.looks("ok", "unknown", "ok"), self.NOW))
        self.assertIn("Nothing did.", monitoring.changes([], self.looks("ok", "bad"), self.NOW))
        refused = [{"environment": "Live", "check": "Alarms", "name": "Alarms"}]
        self.assertIn("was OK", monitoring.changes(refused, self.looks("ok", "bad"), self.NOW))

    def test_a_busy_environment_does_not_push_out_what_changed_in_a_quiet_one(self):
        both = [{"environment": name, "check": "Alarms", "name": "errors"} for name in ("Live", "Test")]
        looks = self.looks("ok", "bad", *["ok", "bad"] * monitoring.MOST_CHANGES)
        looks[0][1]["Test|Alarms|errors"], looks[1][1]["Test|Alarms|errors"] = ["ok", {}], ["warn", {}]
        page = monitoring.changes(both, looks, self.NOW)
        self.assertEqual((page.count('data-of="Live"'), page.count('data-of="Test"')), (monitoring.MOST_CHANGES, 1))
        self.assertIn(f"{monitoring.MOST_CHANGES + 1} more happened", page)

    def test_a_day_on_which_nothing_could_be_told_is_no_good_day(self):
        mine = [{"environment": "Live", "kind": "web", "status": "unknown"}]
        self.assertIn("Nothing could be told", monitoring.cards(mine, self.looks("unknown", "unknown"), self.NOW))
        self.assertIn("50% of its last day", monitoring.cards(mine, self.looks("ok", "unknown", "bad"), self.NOW))

    def test_a_card_has_the_worst_of_each_service_and_of_the_day(self):
        thing = {"environment": "Live", "kind": "aws-alarms"}
        results = [{**thing, "status": "ok"}, {**thing, "status": "bad"}, {**thing, "kind": "web", "status": "ok"}]
        page = monitoring.cards(results, self.looks("ok", "ok", "bad", "ok"), self.NOW)
        self.assertIn('<article data-of="Live" data-status="bad">', page)
        self.assertIn("CloudWatch Alarms <b>1 of 2</b>", page)
        self.assertIn("75% of its last day had no problem", page)
        self.assertEqual(len(re.findall("<i ", page)), monitoring.PARTS)

    def test_environments_with_one_number_share_a_chart_and_a_short_peak_stays(self):
        at = [self.NOW - 60 * n for n in reversed(range(300))]
        looks = [
            (
                when,
                {f"{name}|CPU|CPU": ["ok", {"%": {150: 99, 160: 1, 299: 12}.get(n, 10)}] for name in ("Test", "Live")},
            )
            for n, when in enumerate(at)
        ]
        results = [{"environment": name} for name in ("Test", "Live")]
        limits = {f"{name}|CPU|CPU": {"bad_above": 90} for name in ("Test", "Live")}
        page = monitoring.charts(results, looks, limits, self.NOW)
        found = [json.loads(html.unescape(one)) for one in re.findall('data-chart="(.*?)"', page)]
        self.assertEqual([[name for name, _, _ in one] for one in found], [["Test", "Live"]] * len(monitoring.WINDOWS))
        for one in found:
            values = [value for _, value in one[0][2]]
            self.assertEqual((max(values), min(values), values[-1]), (99, 1, 12))
            self.assertLessEqual(len(values), monitoring.POINTS + 1)
        self.assertIn("Problem above 90", page)
        limits["Test|CPU|CPU"] = {"bad_above": 50}
        self.assertNotIn("Problem above", monitoring.charts(results, looks, limits, self.NOW))
        self.assertIn("They show after a few looks", monitoring.charts(results, looks[:2], {}, self.NOW))


if __name__ == "__main__":
    unittest.main()
