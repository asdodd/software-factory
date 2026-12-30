"""The keys a person pastes for an environment, for its checks and log queries only.

A value is only ever in the memory of the process that took the paste, which is the served board
(factory.key_holder). The control folder remembers their names and when they were set, never a value. A check gets
them only when the program it runs is one that was there at the paste, and factory.handover hands them over.
Nothing here puts a value into an error message, and only names that a check can need are taken.
"""

import base64
import hashlib
import json
import os
import re
import secrets
import shutil
import time
from collections.abc import Callable, Iterable, Mapping, MutableMapping
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import NotRequired, TypedDict
from urllib.parse import quote, quote_plus

from factory.store import environment_keys_dir, locked, write_atomic
from factory.version import KIT

NAMED = "keys"
"""A command check lists the names it needs, such as keys = ["PORTAL_TOKEN"]."""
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
LOST = "Paste them again: the factory keeps an environment's keys only in memory, and no longer holds these."
CHANGED = "Paste them again: what this check runs has changed since they were pasted, so it doesn't get them."
UNSEEN = (
    "Paste them again with this check's box ticked: it reads them from its environment, which other programs can see."
)
FROM = "keys_from"
"""A command check with keys_from = "stdin" reads them as NAME=value lines on its standard input."""
STEERS = ("file://", "fileb://", "@=")


class Refused(Exception):
    pass


class Held(TypedDict):
    """What is remembered on disk about pasted keys."""

    id: str
    names: list[str]
    since: float
    verdict: NotRequired[str]


@dataclass(frozen=True)
class _Secret:
    values: dict[str, str] = field(repr=False)
    programs: frozenset[str]
    seen: frozenset[str]
    """The programs the person let have them in their environment."""


_HELD: dict[str, _Secret] = {}
"""The values, by the id of what is remembered about them."""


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
    return environment_keys_dir(control) / "names.json"


def _read(control: str | Path) -> dict:
    try:
        found = json.loads(_file(control).read_text())
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def load(control: str | Path) -> dict[str, Held]:
    return _read(control).get("environments", {})


def _change(control: str | Path, how: Callable[[dict], object]) -> None:
    """Read, change and write under one lock, so that a look can't undo what was pasted meanwhile."""
    path = _file(control)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with locked(path.with_name("lock")):
        kept = _read(control)
        before = json.dumps(kept)
        kept.setdefault("environments", {})
        how(kept)
        if json.dumps(kept) != before:
            write_atomic(path, json.dumps(kept))


def _listed(value: object) -> list[str]:
    if isinstance(value, str):
        return [value]
    return [str(one) for one in value] if isinstance(value, list) else []


def _identity(word: str, first: bool) -> str | None:
    """The file a word of a command stands for, and what it holds. "" for a word that names no file, and None when
    what would run can't be told."""
    found = shutil.which(word) if first else None
    try:
        path = KIT / (found or word)
        there = path.is_file()
    except (OSError, ValueError):
        there = False
    if not there:
        return None if first else ""
    try:
        with path.open("rb") as file:
            return f"{path} {hashlib.file_digest(file, 'sha256').hexdigest()}"
    except OSError:
        return None


def program(kind: str, settings: Mapping) -> str:
    """What a check of this kind would run with keys set, or nothing when it takes none or that can't be told."""
    if kind.startswith("aws-"):
        family, words, names = "aws", _listed(settings.get("aws")) or ["aws"], []
    elif kind == "command":
        family, words, names = kind, _listed(settings.get("command")), sorted(_listed(settings.get(NAMED)))
    else:
        return ""
    found = [_identity(word, at == 0) for at, word in enumerate(words)]
    if None in found:
        return ""
    return json.dumps([family, list(zip(words, found, strict=True)), names, settings.get(FROM)])


def wanted(kind: str, settings: Mapping, names: Iterable[str]) -> set[str]:
    """Which of the pasted names a check is given."""
    if kind.startswith("aws-"):
        return set(names) & set(STANDARD)
    if kind == "command":
        return set(names) & set(_listed(settings.get(NAMED)))
    return set()


def _steers(value: object) -> bool:
    """Whether a setting of an AWS check could be read as an option of `aws`, such as --endpoint-url."""
    if isinstance(value, str):
        return value.strip().startswith("-") or any(part in value.lower() for part in STEERS)
    if isinstance(value, dict):
        return any(map(_steers, [*value, *value.values()]))
    return isinstance(value, list) and any(map(_steers, value))


def given(control: str | Path, name: str, kind: str, settings: Mapping) -> tuple[dict[str, str], str]:
    """(the values this check of the environment `name` gets, why it can't be run). Only the process that holds
    them has any."""
    held = load(control).get(name)
    need = wanted(kind, settings, held["names"]) if held else set()
    if not held or not need:
        return {}, ""
    secret = _HELD.get(held["id"])
    if not secret:
        return {}, LOST
    steered = kind.startswith("aws-") and _steers({k: v for k, v in settings.items() if k != "aws"})
    if steered or program(kind, settings) not in secret.programs:
        return {}, CHANGED
    if kind == "command" and settings.get(FROM) != "stdin" and program(kind, settings) not in secret.seen:
        return {}, UNSEEN
    return {one: secret.values[one] for one in need if one in secret.values}, ""


def secrets_of(control: str | Path, name: str) -> dict[str, str]:
    """Every value this process holds for an environment, to blank out of what is said about it."""
    held = load(control).get(name)
    secret = _HELD.get(held["id"]) if held else None
    return dict(secret.values) if secret else {}


def seen(held: Held, kind: str, settings: Mapping) -> bool:
    """Whether the person let this check have the keys in its environment."""
    secret = _HELD.get(held["id"])
    return secret is not None and program(kind, settings) in secret.seen


def holds(held: Held) -> bool:
    """Whether this process has the values."""
    return held["id"] in _HELD


def save(
    control: str | Path,
    name: str,
    values: Mapping[str, str],
    checks: Iterable[tuple[str, Mapping]],
    now: float | None = None,
    shown: Iterable[tuple[str, Mapping]] = (),
) -> None:
    """Hold the values in this process. `checks` are the environment's (kind, settings) as they are now, and
    `shown` those the person let have the values in their environment."""
    programs = frozenset(program(kind, settings) for kind, settings in checks) - {""}
    open_to = frozenset(program(kind, settings) for kind, settings in shown) - {""}
    held = Held(id=secrets.token_hex(16), names=sorted(values), since=time.time() if now is None else now)
    forget(control, name)
    _HELD[held["id"]] = _Secret(dict(values), programs, open_to)
    _change(control, lambda kept: kept["environments"].update({name: held}))


def forget(control: str | Path, name: str) -> None:
    held = load(control).get(name)
    if held:
        _HELD.pop(held["id"], None)
        _change(control, lambda kept: kept["environments"].pop(name, None))


def rename(control: str | Path, old: str, new: str) -> None:

    def move(kept: dict) -> None:
        if old in kept["environments"]:
            kept["environments"][new] = kept["environments"].pop(old)

    if old != new and old in load(control):
        _change(control, move)


def judge(control: str | Path, verdicts: Mapping[str, str], looked_at: float) -> None:
    """What a look begun at `looked_at` found. Keys pasted since then are not judged by it."""

    def mark(kept: dict) -> None:
        for name, verdict in verdicts.items():
            held = kept["environments"].get(name)
            if held and held["since"] <= looked_at:
                held["verdict"] = verdict

    if verdicts:
        _change(control, mark)


def verdict(held: Held, now: float) -> str:
    secret = _HELD.get(held["id"])
    try:
        said = secret.values["AWS_CREDENTIAL_EXPIRATION"] if secret else ""
        if datetime.fromisoformat(said.replace("Z", "+00:00")).timestamp() <= now:
            return REFUSED
    except (KeyError, ValueError):
        pass
    return held.get("verdict", UNCHECKED)


def drop_old(control: str | Path) -> None:
    """Remember the names and times in a `keys.json`, and remove the file with its values."""
    folder = environment_keys_dir(control)
    old = [*folder.glob("keys.json"), *folder.glob(".keys.json.*.tmp")]
    if not old:
        return

    def take(kept: dict) -> None:
        for path in old:
            try:
                for name, one in json.loads(path.read_text()).items():
                    held = Held(id=secrets.token_hex(16), names=sorted(one["values"]), since=one["since"])
                    kept["environments"].setdefault(name, held)
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                pass
            path.unlink(missing_ok=True)
        kept["old_deleted"] = True

    _change(control, take)


def old_deleted(control: str | Path) -> bool:
    """Whether the page still has to say that a `keys.json` was removed."""
    return bool(_read(control).get("old_deleted"))


def old_seen(control: str | Path) -> None:
    _change(control, lambda kept: kept.pop("old_deleted", None))


def leave_out(environment: MutableMapping[str, str], cfg: Mapping) -> None:
    """Take the names of every environment's keys out of what an agent is started with."""
    for one in cfg.get("environments", {}).get("list", []):
        for name in allowed(one):
            environment.pop(name, None)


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
        mine["AWS_CONFIG_FILE"] = mine["AWS_SHARED_CREDENTIALS_FILE"] = os.devnull
    return {**mine, **values}


def _shapes(secret: str) -> set[str]:
    """A value as it is, and as a program may show it: in a URL, in JSON or in base64, also inside a longer text."""
    found = {secret, quote(secret, safe=""), quote(secret), quote_plus(secret)}
    found |= {re.sub(r"%[0-9A-F]{2}", lambda one: one[0].lower(), shape) for shape in found}
    for ascii_only in (True, False):
        inside = json.dumps(secret, ensure_ascii=ascii_only)[1:-1]
        found |= {inside, inside.replace("/", "\\/")}
    raw = secret.encode()
    for encode in (base64.b64encode, base64.urlsafe_b64encode):
        whole = encode(raw).decode()
        found |= {whole, whole.rstrip("=")}
        for before in (0, 1, 2):
            core = encode(bytes(before) + raw).decode()[(8 * before + 5) // 6 : 8 * (before + len(raw)) // 6]
            if len(core) >= 8:
                found.add(core)
    return found - {""}


def scrub(text: str, values: Mapping[str, str] | Iterable[tuple[str, str]]) -> str:
    shapes = {shape for name, value in dict(values).items() if name not in PLAIN for shape in _shapes(value)}
    for shape in sorted(shapes, key=len, reverse=True):
        text = text.replace(shape, HIDDEN)
    return text
