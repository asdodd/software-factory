"""The checks of environments, against a stand-in for the `aws` program and a small web server."""

import json
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

from factory import environments, probe_any, probe_aws, setup, tab_environments
from factory.board_tab import Source
from factory.probing import Check, Unknown, judge

FAKE = """import json, pathlib, sys
folder = pathlib.Path(sys.argv[1]); words = sys.argv[2:]
with open(folder / "asked", "a") as log: log.write(json.dumps(words) + "\\n")
answers = json.loads((folder / "answers.json").read_text())
answer = answers.get(words[1], {})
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
        with self.assertRaisesRegex(Unknown, "longer prefix"):
            self.look(
                probe_aws.buckets,
                {"list-objects-v2": {**said["list-objects-v2"], "NextToken": "x"}},
                **given,
                max_age_hours=1,
            )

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
                self.wfile.write(b"all good")

            def log_message(self, *_):
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        root = f"http://127.0.0.1:{server.server_port}"
        for path, more, status in (
            ("/health", {"contains": "good"}, "ok"),
            ("/health", {"contains": "bad"}, "bad"),
            ("/other", {}, "bad"),
            ("/other", {"status": 503}, "ok"),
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
        self.assertIn("1 Problem, 1 Can&#x27;t Tell".replace("&#x27;", "'"), page)
        self.assertIn("down &lt;b&gt;", page)
        self.assertIn("Checked 10 min ago", page)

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

    def test_without_any_the_page_shows_how_and_its_sample_works(self):
        self.write({})
        self.assertIn("No environment is set up yet", self.page(0))
        self.config.write_text(tab_environments.SAMPLE)
        found = environments.checks(environments.load_config(self.config))
        self.assertEqual([(c.kind, c.settings["profile"]) for c in found], [("aws-alarms", "test"), ("web", "test")])
