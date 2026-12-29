"""The keys a person pastes for an environment, for its checks and log queries only.

They are kept in the control folder, in a file that only the person's account can read. Nothing here puts a
value into an error message, and only names that a check can need are taken.
"""

import json
import os
import re
import time
from collections.abc import Callable, Iterable, Mapping
from datetime import datetime
from pathlib import Path
from typing import NotRequired, TypedDict

from factory.store import environment_keys_dir, locked

NAMED = "keys"
"""A command check lists the other names it needs, such as keys = ["PORTAL_TOKEN"]."""
CREDENTIALS = (
    "AWS_ACCESS_KEY_ID",
    "AWS_SECRET_ACCESS_KEY",
    "AWS_SESSION_TOKEN",
    "AWS_SECURITY_TOKEN",
    "AWS_CREDENTIAL_EXPIRATION",
)
PLAIN = ("AWS_REGION", "AWS_DEFAULT_REGION", "AWS_CREDENTIAL_EXPIRATION")
"""Names whose values are no secret, so they aren't blanked out of what the checks say."""
STANDARD = (*CREDENTIALS, "AWS_REGION", "AWS_DEFAULT_REGION")
FROM_SECTION = {
    "aws_access_key_id": "AWS_ACCESS_KEY_ID",
    "aws_secret_access_key": "AWS_SECRET_ACCESS_KEY",
    "aws_session_token": "AWS_SESSION_TOKEN",
    "aws_security_token": "AWS_SECURITY_TOKEN",
    "region": "AWS_REGION",
}
CHANGES_PROGRAMS = re.compile(
    r"PATH|.*_PATH|LD_.*|DYLD_.*|PYTHON.*|PERL.*|RUBY.*|NODE_.*|JAVA_.*|GIT_.*|SSH_.*|BASH.*|SHELL.*|ZDOTDIR|HOME|ENV|"
    r"IFS|CDPATH|PROMPT_COMMAND|EDITOR|PAGER|TMPDIR|.*_PROXY|FACTORY_.*|AWS_PROFILE|AWS_DEFAULT_PROFILE|"
    r"AWS_CONFIG_FILE|AWS_SHARED_CREDENTIALS_FILE|AWS_CA_BUNDLE|AWS_ENDPOINT.*|AWS_DATA_PATH|SSL_CERT_.*|SSLKEYLOGFILE|"
    r"REQUESTS_CA_BUNDLE|CURL_.*|OPENSSL_.*|XDG_.*|LESSOPEN|LESSCLOSE|NETRC"
)
VARIABLE = re.compile(r"[A-Z][A-Z0-9_]*")
LINE = re.compile(r"(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*;?")
MOST_CHARS = 20_000
HIDDEN = "[key]"
_START = r"(?-i:(?<![A-Za-z])|(?<=[a-z])(?=[A-Z]))"
_END = r"(?-i:(?![a-z]))"
_GAP = r"[\"' :=,()_-]*"
_CREDENTIAL = (
    _START + r"(?:(?:api|access|secret|auth|refresh|session|client)[ _-]?)*(?:token|key|credential|session|password)s?"
)
_LINK = r"(?:(?:included in the request|seems to be|has|have|been|is|are|was|were)[ _-]*)*"
TURNED_AWAY = re.compile(
    "|".join((
        _CREDENTIAL + _GAP + _LINK + r"(?:expired|invalid|not valid|no longer valid|revoked)" + _END,
        _CREDENTIAL + r"[\"' _-]*(?:(?:[:=]|has|have|been|is|are|was|were)[\"' _-]*)+rejected" + _END,
        _START
        + r"(?:expired|invalid|bad|wrong|revoked)"
        + _GAP
        + r"(?:user ?name or )?(?:auth(?!\.[A-Za-z]| *[A-Za-z0-9_/-])|"
        + _CREDENTIAL
        + _END
        + r")",
        r"(?:HTTP(?:/[\d.]+)?|status(?:[ _]?code)?|returned error)" + _GAP + r"401\b",
        r"\b401\b" + _GAP + r"unauthori[sz]ed",
        r"unauthori[sz]ed" + _GAP + r"401\b",
        _CREDENTIAL + _END + r"[^\n]{0,30}authentication failed",
        r"authentication failed[^\n]{0,30}" + _CREDENTIAL + _END,
    )),
    re.IGNORECASE,
)
"""How a command of the person's own says that what it was given is no good."""
REFUSED, ACCEPTED, UNCHECKED = "refused", "accepted", ""


class Refused(Exception):
    pass


class Held(TypedDict):
    values: dict[str, str]
    since: float
    verdict: NotRequired[str]


def allowed(environment: Mapping) -> set[str]:
    """The names one [[environments.list]] takes."""
    listed = {
        str(name)
        for check in environment.get("checks", [])
        if isinstance(check.get(NAMED), list)
        for name in check[NAMED]
    }
    return {*STANDARD, *(n for n in listed if VARIABLE.fullmatch(n) and not CHANGES_PROGRAMS.fullmatch(n))}


def parse(text: str, names: set[str]) -> dict[str, str]:
    """`export NAME=value` lines, plain ones, or one AWS credentials section."""
    if len(text) > MOST_CHARS:
        raise Refused("That is too long to be keys.")
    found: dict[str, str] = {}
    sections = 0
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith(("#", ";")):
            continue
        if line.startswith("[") and line.endswith("]"):
            sections += 1
            if sections > 1:
                raise Refused("Paste one section, not several.")
            continue
        said = LINE.fullmatch(line)
        if not said:
            raise Refused(f"Line {number} isn't NAME=value.")
        name, value = said[1], said[2]
        name = FROM_SECTION.get(name, name)
        if CHANGES_PROGRAMS.fullmatch(name.upper()):
            raise Refused(f"Line {number}: {name.upper()} changes how programs run, so it isn't taken.")
        if name not in names:
            raise Refused(f"Line {number} has a name that no check of this environment needs.")
        if len(value) > 1 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        elif any(c.isspace() for c in value):
            raise Refused(f"Line {number}: a value with spaces needs quotes around it.")
        if not value or not value.isprintable():
            raise Refused(f"Line {number} has no usable value.")
        found[name] = value
    if not found:
        raise Refused("Paste at least one NAME=value line.")
    return found


def _file(control: str | Path) -> Path:
    return environment_keys_dir(control) / "keys.json"


def load(control: str | Path) -> dict[str, Held]:
    try:
        return json.loads(_file(control).read_text())
    except (OSError, ValueError):
        return {}


def _change(control: str | Path, how: Callable[[dict[str, Held]], object]) -> None:
    """Read, change and write under one lock, so that a look can't undo what was pasted meanwhile."""
    path = _file(control)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with locked(path.with_name("lock")):
        kept = load(control)
        before = json.dumps(kept)
        how(kept)
        if json.dumps(kept) == before:
            return
        fresh = path.with_name(f".{path.name}.{os.getpid()}.tmp")
        fresh.unlink(missing_ok=True)
        with os.fdopen(os.open(fresh, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as out:
            json.dump(kept, out)
        fresh.rename(path)


def save(control: str | Path, name: str, values: dict[str, str], now: float | None = None) -> None:
    held = Held(values=values, since=time.time() if now is None else now)
    _change(control, lambda kept: kept.update({name: held}))


def forget(control: str | Path, name: str) -> None:
    if name in load(control):
        _change(control, lambda kept: kept.pop(name, None))


def rename(control: str | Path, old: str, new: str) -> None:
    def move(kept: dict[str, Held]) -> None:
        if old in kept:
            kept[new] = kept.pop(old)

    if old != new and old in load(control):
        _change(control, move)


def judge(control: str | Path, verdicts: Mapping[str, str], looked_at: float) -> None:
    """What a look begun at `looked_at` found. Keys pasted since then are not judged by it."""

    def mark(kept: dict[str, Held]) -> None:
        for name, verdict in verdicts.items():
            if name in kept and kept[name]["since"] <= looked_at:
                kept[name]["verdict"] = verdict

    if verdicts:
        _change(control, mark)


def verdict(held: Held, now: float) -> str:
    try:
        ends = datetime.fromisoformat(held["values"]["AWS_CREDENTIAL_EXPIRATION"].replace("Z", "+00:00"))
        if ends.timestamp() <= now:
            return REFUSED
    except (KeyError, ValueError):
        pass
    return held.get("verdict", UNCHECKED)


def listed(settings: Mapping, values: Mapping[str, str]) -> bool:
    """Whether a command check names one of the pasted keys, so that how it goes says something about them."""
    names = settings.get(NAMED)
    return isinstance(names, list) and any(name in values for name in names)


def signs_in(values: Mapping[str, str]) -> bool:
    return "AWS_ACCESS_KEY_ID" in values


def environ(values: Mapping[str, str]) -> dict[str, str] | None:
    """What a check's program is started with. Pasted AWS keys replace every sign-in the factory has itself."""
    if not values:
        return None
    mine = dict(os.environ)
    if signs_in(values):
        for name in (*CREDENTIALS, "AWS_PROFILE", "AWS_DEFAULT_PROFILE"):
            mine.pop(name, None)
    return {**mine, **values}


def scrub(text: str, values: Mapping[str, str] | Iterable[tuple[str, str]]) -> str:
    secrets = sorted((v for k, v in dict(values).items() if k not in PLAIN), key=len, reverse=True)
    for secret in secrets:
        text = text.replace(secret, HIDDEN)
    return text
