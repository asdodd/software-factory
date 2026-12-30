"""Checks that work for any environment: an address that should answer, and a command of your own."""

import json
import subprocess
import time
import urllib.error
import urllib.request
from dataclasses import replace

from factory import env_keys, handover
from factory.probing import (
    BAD,
    NUMBER,
    OK,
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

MOST = 1_000_000


@declare(
    Field("url", "Address", needed=True, hint="https://test.example.com/health"),
    Field("status", "Expected Status", NUMBER, hint="200"),
    Field("contains", "Page Says"),
    Field("warn_above", "Warn Above, ms", NUMBER),
    Field("bad_above", "Problem Above, ms", NUMBER),
)
def web(check: Check) -> list[Result]:
    """Checks that an address answers with the expected status and text. Also times the answer in milliseconds."""
    url, wanted = str(check.need("url")), int(check.settings.get("status", 200))
    if not url.startswith(("http://", "https://")):
        raise Missing("url should start with http:// or https://")
    started = time.monotonic()
    try:
        with urllib.request.urlopen(url, timeout=SECONDS) as answer:
            status, text = answer.status, answer.read(MOST).decode(errors="replace")
    except urllib.error.HTTPError as e:
        status, text = e.code, e.read(MOST).decode(errors="replace")
        e.close()
    except (OSError, ValueError) as e:
        return [Result(check.name, BAD, f"No answer: {e}", url, missing=True)]
    took = round((time.monotonic() - started) * 1000)
    metrics = {"Answer ms": float(took)}
    if status != wanted:
        return [Result(check.name, BAD, f"Answered {status}, not {wanted}", url, metrics, missing=True)]
    if check.settings.get("contains", "") not in text:
        why = f"The page doesn't say {check.settings['contains']!r}"
        return [Result(check.name, BAD, why, url, metrics, missing=True)]
    return [Result(check.name, judge(took, check.settings), f"Answered {status} in {took} ms", url, metrics)]


def _said(check: Check, one: object) -> Result:
    if not isinstance(one, dict) or one.get("status") not in (OK, WARN, BAD, UNKNOWN):
        raise Unknown("each result should have a status of ok, warn, bad or unknown")
    link = str(one.get("link", ""))
    return Result(
        str(one.get("name", check.name)),
        one["status"],
        str(one.get("detail", "")),
        link if link.startswith(("http://", "https://")) else "",
        {str(name): float(value) for name, value in one.get("metrics", {}).items()},
    )


def _turned_away(said: str) -> bool:
    return bool(env_keys.TURNED_AWAY.search(said.replace(env_keys.HIDDEN, "")))


def command(check: Check) -> list[Result]:
    """Runs a program. It can print a JSON list of results. For other output, the exit code counts."""
    words = check.listed("command") or [check.need("command")]
    seconds = float(check.settings.get("seconds", SECONDS))
    try:
        if check.keys and check.settings.get(env_keys.FROM) == "stdin":
            done = handover.on_stdin(words, check.keys, seconds)
        else:
            done = subprocess.run(
                words,
                capture_output=True,
                text=True,
                timeout=seconds,
                stdin=subprocess.DEVNULL,
                env=env_keys.environ(check.keys),
            )
    except (OSError, subprocess.TimeoutExpired) as e:
        raise Unknown(f"the command didn't finish: {e}") from e
    out, err = (env_keys.scrub(said, check.keys) for said in (done.stdout, done.stderr))
    try:
        found = json.loads(out)
    except ValueError:
        found = None
    used = env_keys.listed(check.settings, check.keys)
    if isinstance(found, list):
        results = [_said(check, one) for one in found]
        return [replace(one, refused=used and one.status == BAD and _turned_away(one.detail)) for one in results]
    if used and done.returncode and _turned_away(f"{out}\n{err}"):
        last = (err.strip() or out.strip()).splitlines()[-1]
        raise KeysRefused(last[:300])
    last = ((out if not done.returncode else err or out).strip().splitlines() or [""])[-1]
    return [Result(check.name, BAD if done.returncode else OK, last[:300])]


PROBES = {"web": web, "command": command}
