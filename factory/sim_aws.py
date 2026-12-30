"""The simulator's stand-in for the `aws` program: made-up answers, some of them bad news."""

import configparser
import json
import math
import os
import shlex
import subprocess
import sys
import time
from fnmatch import fnmatchcase


def _token() -> str:
    """The session token it signs in with, asked for as `aws` asks a credential_process."""
    config = configparser.RawConfigParser()
    config.read(os.environ.get("AWS_CONFIG_FILE", os.devnull))
    command = config.get("default", "credential_process", fallback="")
    if not command:
        return os.environ.get("AWS_SESSION_TOKEN", "")
    said = subprocess.run(shlex.split(command), capture_output=True, text=True, check=True).stdout
    return str(json.loads(said).get("SessionToken", ""))


def _at(minutes_ago: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(time.time() - minutes_ago * 60))


def _alarm(name: str, state: str, why: str) -> dict:
    return {"AlarmName": name, "StateValue": state, "StateReason": why}


def _stack(name: str, status: str, why: str = "") -> dict:
    more = {"StackStatusReason": why} if why else {}
    return {"StackName": name, "StackId": f"arn:aws:cloudformation:sim:{name}", "StackStatus": status, **more}


def _instance(number: int, name: str, state: str = "running") -> dict:
    return {"InstanceId": f"i-{number:04}", "State": {"Name": state}, "Tags": [{"Key": "Name", "Value": name}]}


def _healthy(number: int, status: str = "ok") -> dict:
    return {"InstanceId": f"i-{number:04}", "SystemStatus": {"Status": "ok"}, "InstanceStatus": {"Status": status}}


def _filtered(machines: list[dict], words: list[str]) -> list[dict]:
    """What `--filters Name=tag:<name>,Values=<value>` leaves."""
    for one in words:
        name, found, value = one.partition(",Values=")
        if found and name.startswith("Name=tag:"):
            tag = name.removeprefix("Name=tag:")
            machines = [
                machine
                for machine in machines
                if any(t["Key"] == tag and fnmatchcase(t["Value"], value) for t in machine["Tags"])
            ]
    return machines


def answer(words: list[str]) -> dict:
    given = dict(zip(words, words[1:], strict=False))
    token = _token()
    ops = given.get("--profile") == "ops" or "-ops-" in token
    wave = math.sin(time.time() / 60)
    if "describe-alarms" in words:
        late = "Threshold Crossed: 3 datapoints were greater than the threshold (25.0)."
        fine = "Threshold Crossed: 1 datapoint was not greater than the threshold (25.0)."
        errors = _alarm("portal-5xx-errors", "ALARM" if ops else "OK", late if ops else fine)
        return {"MetricAlarms": [errors, _alarm("billing-queue-age", "OK", fine)], "CompositeAlarms": []}
    if "get-metric-statistics" in words:
        value = (62 if ops else 24) + 14 * wave
        return {"Datapoints": [{"Timestamp": _at(ago), "Average": round(value - ago / 5, 1)} for ago in (10, 5, 0)]}
    if "describe-stacks" in words:
        why = "The following resource(s) failed to update: [SearchIndex]."
        search = _stack("search", "UPDATE_COMPLETE") if ops else _stack("search", "UPDATE_ROLLBACK_COMPLETE", why)
        return {"Stacks": [_stack("portal", "UPDATE_COMPLETE"), search]}
    if "describe-instances" in words:
        jobs = _instance(3, "nightly-jobs", "running" if ops else "stopped")
        machines = [_instance(1, "portal-web"), _instance(2, "billing-web"), jobs]
        return {"Reservations": [{"Instances": _filtered(machines, words)}]}
    if "describe-instance-status" in words:
        return {"InstanceStatuses": [_healthy(1), _healthy(2, "impaired" if ops else "ok"), _healthy(3)]}
    if "list-objects-v2" in words:
        return {
            "Contents": [{"Key": "backups/portal.dump", "LastModified": _at(60 * (31 if ops else 5)), "Size": 4096}]
        }
    if "describe-log-groups" in words:
        return {"logGroups": [{"logGroupName": "/aws/lambda/portal"}, {"logGroupName": "/aws/lambda/billing"}]}
    if "filter-log-events" in words:
        said = "ERROR database timeout after 30s, request r-118" if ops else "ERROR could not send mail (made up)"
        at = int((time.time() - 600) * 1000)
        return {"events": [{"timestamp": at, "logStreamName": "2026/01/01/[$LATEST]a1", "message": said}]}
    return {}


if __name__ == "__main__":
    if "describe-db-instances" in sys.argv and "expired" in _token():
        sys.exit("An error occurred (ExpiredToken): The security token included in the request is expired")
    if "describe-db-instances" in sys.argv:
        sys.exit("An error occurred (AccessDenied): this made-up user may not call DescribeDBInstances")
    print(json.dumps(answer(sys.argv[1:])))
