"""Whether git itself can fetch from each repo and push to it, without being asked for a password.

A token that works for a tool's API says nothing about that. The push is a dry run, so nothing changes.
"""

import os
import re
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import NamedTuple
from urllib.parse import urlsplit

from factory import services
from factory.bitbucket import CLOUD_HOST
from factory.remote import Issue
from factory.version import KIT

SECONDS = 20
BRANCH = "refs/heads/ai/factory-access-check"
DENIED = re.compile(
    r"authentication failed|could not read (username|password)|permission denied|terminal prompts disabled"
    r"|access denied|publickey|returned error: 40[13]|not allowed to push|write access to repository not granted",
    re.IGNORECASE,
)


class Said(NamedTuple):
    path: str
    issue: Issue
    denied: bool


def _ssh(args: tuple[str | Path, ...]) -> str:
    """The ssh that git would use here."""
    if named := os.environ.get("GIT_SSH_COMMAND"):
        return named
    at = args[:2] if args[:1] == ("-C",) else ()
    set_up = subprocess.run(["git", *map(str, at), "config", "core.sshCommand"], capture_output=True, text=True)
    return set_up.stdout.strip() or "ssh"


def _git(*args: str | Path) -> tuple[bool, str]:
    """(whether it worked, what it said)."""
    done = quiet(*args)
    return done.returncode == 0, done.stderr


def quiet(*args: str | Path) -> subprocess.CompletedProcess[str]:
    """One git command. Nothing may prompt: not git, not its helpers and not ssh."""
    env = {
        **os.environ,
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_ASKPASS": "false",
        "SSH_ASKPASS": "false",
        "GCM_INTERACTIVE": "never",
        "GIT_SSH_COMMAND": f"{_ssh(args)} -o BatchMode=yes",
        "LC_ALL": "C",
    }
    try:
        return subprocess.run(
            ["git", *map(str, args)],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=SECONDS,
            env=env,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
        )
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(args, 1, "", "no answer")
    except OSError as e:
        return subprocess.CompletedProcess(args, 1, "", str(e))


def web_addresses(cfg: dict, path: str) -> list[str]:
    """Where a repo that isn't cloned here can be reached: over https, then over ssh."""
    code = cfg.get("code", {})
    kind = code.get("kind", "")
    url = str(code.get("url", "")).rstrip("/")
    if kind == "github":
        parts = urlsplit(url or "https://api.github.com")
        host = parts.netloc.removeprefix("api.")
        base, ssh = f"{parts.scheme}://{host}", parts.hostname or host
    elif kind == "bitbucket-cloud":
        base, ssh = f"https://{CLOUD_HOST}", CLOUD_HOST
    else:
        base, ssh = url, urlsplit(url).hostname or ""
    web = f"{base}/scm/{path}.git" if kind == "bitbucket" else f"{base}/{path}.git"
    return [web, f"git@{ssh.removeprefix('api.')}:{path}.git"]


def _how(address: str) -> str:
    """How to sign git in for this address, which is never shown with a user or password in it."""
    if "://" not in address:
        return "Add your SSH key to your account there, and load it with ssh-add."
    parts = urlsplit(address)
    bare = f"{parts.scheme}://{parts.netloc.rpartition('@')[2]}{parts.path}"
    helper = {"github.com": "gh auth login, then gh auth setup-git", CLOUD_HOST: ""}.get(parts.hostname or "", "")
    if helper:
        return f"Sign git in: run {helper}."
    return f"Sign git in: run git ls-remote {bare} in a terminal once, with a credential helper that keeps it."


def _try(where: tuple[str | Path, ...], address: str, scratch: str) -> tuple[str, str]:
    """("", "") when both work, else (what didn't, what git said)."""
    ok, said = _git(*where, "ls-remote", "--heads", address)
    if not ok:
        return "fetch from", said
    source = where or ("-C", scratch)
    ok, said = _git(
        *source, "-c", "core.hooksPath=/dev/null", "push", "--dry-run", "--no-verify", address, f"HEAD:{BRANCH}"
    )
    return ("", "") if ok else ("push to", said)


def _one(cfg: dict, root: Path, name: str, path: str, scratch: str, stops: str) -> Said | None:
    clone = root / "repos" / name
    where: tuple[str | Path, ...] = ()
    addresses = web_addresses(cfg, path)
    if (clone / ".git").exists():
        where, addresses = ("-C", clone), ["origin"]
    failed = []
    for address in addresses:
        what, said = _try(where, address, scratch)
        if not what:
            return None
        failed.append((what, said))
    denied = any(DENIED.search(said) for _, said in failed)
    what = next((what for what, said in failed if DENIED.search(said)), failed[0][0])
    shown = addresses[0]
    if where:
        ok, origin = _remote(clone)
        shown = origin if ok else shown
    fix = _how(shown) if denied else "Check that the address can be reached from this computer."
    issue = Issue(
        text=f"git can't {what} repo {path}", fix=fix, stops=[stops], about=f"repo {path}", setting="scope.repos"
    )
    return Said(path, issue, denied)


def _remote(clone: Path) -> tuple[bool, str]:
    done = subprocess.run(["git", "-C", str(clone), "remote", "get-url", "origin"], capture_output=True, text=True)
    return done.returncode == 0, done.stdout.strip()


def problems(cfg: dict, names: list[str] | None = None, root: Path = KIT) -> list[Said]:
    """For each repo the factory works in, or each of `names`."""
    if services.is_file(cfg) or cfg.get("code", {}).get("kind") not in services.CODE:
        return []
    paths = services.projects(cfg)
    wanted = [(n, paths[n]) for n in (names or cfg.get("scope", {}).get("repos", [])) if n in paths]
    if not wanted:
        return []
    stops = services.names(cfg)[-1]
    with tempfile.TemporaryDirectory() as scratch:
        _git("init", "-q", scratch)
        who = ("-c", "user.name=factory", "-c", "user.email=factory@localhost", "-c", "commit.gpgsign=false")
        _git("-C", scratch, *who, "commit", "-q", "--no-verify", "--allow-empty", "-m", "access check")
        with ThreadPoolExecutor(min(8, len(wanted))) as pool:
            found = pool.map(lambda one: _one(cfg, root, one[0], one[1], scratch, stops), wanted)
            return [one for one in found if one]
