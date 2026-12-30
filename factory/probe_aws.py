"""Checks of AWS, through the `aws` program and the sign-in it already has. Each one only reads.

Every check takes `region`, `profile` and `aws` (the program, when it isn't `aws`).
"""

import datetime
import json
import os
import re
import subprocess
import time
from collections import Counter
from collections.abc import Iterable
from fnmatch import fnmatchcase
from typing import Any
from urllib.parse import quote

from factory import env_keys, handover
from factory.probing import (
    BAD,
    NAMES,
    NUMBER,
    OK,
    PAIRS,
    SECONDS,
    UNKNOWN,
    WARN,
    Check,
    Field,
    KeysRefused,
    Missing,
    Result,
    Unknown,
    declare,
    judge,
)

NEWEST_OF = 1000
RDS_BAD = ("failed", "storage-full", "stopped", "incompatible-*", "inaccessible-*", "restore-error")
NOT_THERE = re.compile(r"NoSuch|NotFound|Not Found|\(404\)|config profile .* could not be found")
NOT_SIGNED_IN = re.compile(
    r"ExpiredToken|RequestExpired|token .*expired|InvalidClientTokenId|UnrecognizedClientException|AuthFailure|"
    r"SignatureDoesNotMatch|InvalidAccessKeyId|security token .*invalid|Unable to locate credentials|"
    r"Partial credentials"
)
PLACE = (
    Field("region", "Region", shared=True, hint="us-east-1"),
    Field("profile", "Profile", shared=True, hint="test"),
)
MATCH = Field("match", "Names Like", NAMES, hint="portal-*")


def _call(check: Check, *words: str) -> Any:
    command = [*(check.listed("aws") or ["aws"]), *words, "--output", "json"]
    for name in ("region", "profile"):
        if check.settings.get(name) and not (name == "profile" and env_keys.signs_in(check.keys)):
            command += [f"--{name}", str(check.settings[name])]
    try:
        if env_keys.signs_in(check.keys):
            done = handover.aws(command, check.keys, SECONDS)
        else:
            done = subprocess.run(
                command,
                capture_output=True,
                text=True,
                timeout=SECONDS,
                stdin=subprocess.DEVNULL,
                env={**os.environ, **{k: v for k, v in check.keys.items() if k in env_keys.PLAIN}},
            )
    except FileNotFoundError:
        raise Unknown(f"there is no {command[0]} program here") from None
    except subprocess.TimeoutExpired:
        raise Unknown(f"aws {words[0]} {words[1]} took over {SECONDS} seconds") from None
    if done.returncode:
        said = env_keys.scrub(" ".join(done.stderr.split()), check.keys)[-300:] or f"aws {words[0]} {words[1]} failed"
        if env_keys.signs_in(check.keys) and NOT_SIGNED_IN.search(said):
            raise KeysRefused(said)
        raise (Missing if NOT_THERE.search(said) else Unknown)(said)
    return json.loads(done.stdout or "{}")


def _console(check: Check, service: str, at: str) -> str:
    region = check.settings.get("region")
    return f"https://{region}.console.aws.amazon.com/{service}/home?region={region}#{at}" if region else ""


def _wanted(check: Check, name: str) -> bool:
    """`match` takes names or patterns such as portal-*. Without it, everything counts."""
    patterns = check.listed("match")
    return not patterns or any(fnmatchcase(name, pattern) for pattern in patterns)


def _some(results: Iterable[Result], what: str) -> list[Result]:
    """A check that finds nothing to look at is a mistake in its settings, not good news."""
    found = list(results)
    if not found:
        raise Missing(f"no {what} matches its settings")
    return found


def _when(text: str) -> float:
    return datetime.datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()


@declare(
    MATCH,
    *PLACE,
)
def alarms(check: Check) -> list[Result]:
    """CloudWatch alarms, metric and composite."""
    said = _call(check, "cloudwatch", "describe-alarms", "--alarm-types", "MetricAlarm", "CompositeAlarm")
    states = {"OK": OK, "ALARM": BAD, "INSUFFICIENT_DATA": UNKNOWN}
    return _some(
        (
            Result(
                one["AlarmName"],
                states.get(one["StateValue"], UNKNOWN),
                one.get("StateReason", ""),
                _console(check, "cloudwatch", f"alarmsV2:alarm/{quote(one['AlarmName'], safe='')}"),
            )
            for one in [*said.get("MetricAlarms", []), *said.get("CompositeAlarms", [])]
            if _wanted(check, one["AlarmName"])
        ),
        "alarm",
    )


@declare(
    Field("namespace", "Namespace", needed=True, hint="AWS/EC2"),
    Field("metric", "Metric", needed=True, hint="CPUUtilization"),
    Field("dimensions", "Dimensions", PAIRS, hint="InstanceId=i-0123"),
    Field("statistic", "Statistic", hint="Average"),
    Field("period", "Period, Seconds", NUMBER, hint="300"),
    Field("unit", "Unit", hint="%"),
    Field("warn_above", "Warn Above", NUMBER),
    Field("bad_above", "Problem Above", NUMBER),
    Field("warn_below", "Warn Below", NUMBER),
    Field("bad_below", "Problem Below", NUMBER),
    Field("empty", "Value Without Data", NUMBER),
    *PLACE,
)
def metric(check: Check) -> list[Result]:
    """The newest value of any CloudWatch metric, such as CPU, errors, or messages in a queue."""
    period, statistic = int(check.settings.get("period", 300)), str(check.settings.get("statistic", "Average"))
    now, window = time.time(), max(3 * period, 900)
    clock = [time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(at)) for at in (now - window, now)]
    ranked = statistic.startswith("p")
    words = ["--namespace", check.need("namespace"), "--metric-name", check.need("metric"), "--period", str(period)]
    words += ["--start-time", clock[0], "--end-time", clock[1]]
    words += ["--extended-statistics" if ranked else "--statistics", statistic]
    dimensions = check.settings.get("dimensions", {})
    if dimensions:
        words += ["--dimensions", *(f"Name={name},Value={value}" for name, value in dimensions.items())]
    points = _call(check, "cloudwatch", "get-metric-statistics", *words).get("Datapoints", [])
    if not points:
        if "empty" not in check.settings:
            raise Missing(f"no data in the last {window // 60} minutes")
        value = float(check.settings["empty"])
    else:
        newest = max(points, key=lambda point: _when(point["Timestamp"]))
        value = float(newest["ExtendedStatistics"][statistic] if ranked else newest[statistic])
    unit = str(check.settings.get("unit", ""))
    label = f"{check.need('metric')} {unit}".strip()
    return [Result(check.name, judge(value, check.settings), "", "", {label: value})]


def _stack(status: str) -> str:
    if status.endswith("_FAILED") or status == "ROLLBACK_COMPLETE":
        return BAD
    return WARN if "ROLLBACK" in status else OK


@declare(
    MATCH,
    *PLACE,
)
def stacks(check: Check) -> list[Result]:
    """Checks for CloudFormation stacks that failed or rolled back."""
    return _some(
        (
            Result(
                one["StackName"],
                _stack(one["StackStatus"]),
                f"{one['StackStatus']} {one.get('StackStatusReason', '')}".strip(),
                _console(check, "cloudformation", f"/stacks/stackinfo?stackId={quote(one['StackId'], safe='')}"),
            )
            for one in _call(check, "cloudformation", "describe-stacks").get("Stacks", [])
            if _wanted(check, one["StackName"])
        ),
        "stack",
    )


def _instance(state: str, health: dict, expect: str) -> tuple[str, str]:
    if state != expect:
        return (WARN if state in ("pending", "stopping", "shutting-down") else BAD), f"{state}, not {expect}"
    said = [health.get(name, {}).get("Status", "") for name in ("SystemStatus", "InstanceStatus")]
    if state != "running" or said == ["ok", "ok"]:
        return OK, state
    about = f"system check: {said[0] or 'none'}, instance check: {said[1] or 'none'}"
    return (BAD if "impaired" in said else WARN), f"running, but {about}"


@declare(
    Field("tags", "Tags", PAIRS, hint="Name=portal-web"),
    MATCH,
    Field("expect", "Expected State", hint="running"),
    *PLACE,
)
def instances(check: Check) -> list[Result]:
    """Checks that EC2 instances run and pass AWS's own checks. `tags` picks them. `expect` sets another state."""
    tags = [f"Name=tag:{name},Values={value}" for name, value in check.settings.get("tags", {}).items()]
    listed = _call(check, "ec2", "describe-instances", *(["--filters", *tags] if tags else []))
    healths = _call(check, "ec2", "describe-instance-status", "--include-all-instances").get("InstanceStatuses", [])
    health = {one["InstanceId"]: one for one in healths}
    expect, found = str(check.settings.get("expect", "running")), []
    there = [
        (next((tag["Value"] for tag in one.get("Tags", []) if tag["Key"] == "Name" and tag["Value"]), ""), one)
        for group in listed.get("Reservations", [])
        for one in group["Instances"]
        if one["State"]["Name"] != "terminated"
    ]
    names = Counter(name for name, _ in there)
    for name, one in there:
        named, state = one["InstanceId"], one["State"]["Name"]
        if not _wanted(check, name or named):
            continue
        name = f"{name} {named}" if name and names[name] > 1 else name or named
        status, detail = _instance(state, health.get(named, {}), expect)
        link = _console(check, "ec2", f"InstanceDetails:instanceId={named}")
        found.append(Result(name, status, detail if named in name else f"{named}: {detail}", link))
    return _some(found, "instance")


def _bucket(check: Check, name: str) -> Result:
    if "max_age_hours" not in check.settings:
        _call(check, "s3api", "head-bucket", "--bucket", name)
        return Result(name, OK, "Can be reached")
    words = ["--bucket", name, "--max-items", str(NEWEST_OF)]
    said = _call(check, "s3api", "list-objects-v2", *words, "--prefix", check.settings.get("prefix", ""))
    if said.get("NextToken"):
        why = f"It has over {NEWEST_OF} files there, so the newest can't be told: give a longer prefix"
        return Result(name, UNKNOWN, why)
    files = said.get("Contents") or []
    if not files:
        return Result(name, BAD, "No file there")
    newest = max(files, key=lambda one: _when(one["LastModified"]))
    hours = round((time.time() - _when(newest["LastModified"])) / 3600, 1)
    late = hours > check.settings["max_age_hours"]
    metrics = {"Newest file, hours old": hours, "Files": float(len(files))}
    return Result(name, BAD if late else OK, f"{newest['Key']} is {hours:g} hours old", "", metrics)


@declare(
    Field("buckets", "Buckets", NAMES, needed=True),
    Field("prefix", "Prefix", hint="backups/"),
    Field("max_age_hours", "Newest File, Hours", NUMBER),
    *PLACE,
)
def buckets(check: Check) -> list[Result]:
    """Checks that S3 buckets can be reached. With max_age_hours, checks for a new file under `prefix` instead."""
    check.need("buckets")

    def one(name: str) -> Result:
        try:
            return _bucket(check, name)
        except Unknown as e:
            refused = isinstance(e, KeysRefused)
            return Result(name, UNKNOWN, str(e), missing=isinstance(e, Missing), refused=refused)

    return _some((one(name) for name in check.listed("buckets")), "bucket")


@declare(
    Field("cluster", "Cluster", needed=True),
    Field("services", "Services", NAMES),
    MATCH,
    *PLACE,
)
def services(check: Check) -> list[Result]:
    """Checks that ECS services in a cluster run as many tasks as they should."""
    cluster, names = str(check.need("cluster")), check.listed("services")
    names = names or _call(check, "ecs", "list-services", "--cluster", cluster).get("serviceArns", [])
    found = []
    for at in range(0, len(names), 10):
        part = names[at : at + 10]
        for one in _call(check, "ecs", "describe-services", "--cluster", cluster, "--services", *part)["services"]:
            runs, wanted = one["runningCount"], one["desiredCount"]
            status = OK if runs >= wanted else WARN if runs else BAD
            metrics = {"Tasks running": float(runs)}
            found.append(Result(one["serviceName"], status, f"{runs} of {wanted} tasks run", "", metrics))
    return _some((one for one in found if _wanted(check, one.name)), "service")


@declare(
    MATCH,
    *PLACE,
)
def databases(check: Check) -> list[Result]:
    """RDS databases."""

    def status(said: str) -> str:
        return OK if said == "available" else BAD if any(fnmatchcase(said, bad) for bad in RDS_BAD) else WARN

    return _some(
        (
            Result(one["DBInstanceIdentifier"], status(one["DBInstanceStatus"]), one["DBInstanceStatus"])
            for one in _call(check, "rds", "describe-db-instances").get("DBInstances", [])
            if _wanted(check, one["DBInstanceIdentifier"])
        ),
        "database",
    )


PROBES = {
    "aws-alarms": alarms,
    "aws-metric": metric,
    "aws-stacks": stacks,
    "aws-instances": instances,
    "aws-buckets": buckets,
    "aws-services": services,
    "aws-databases": databases,
}
