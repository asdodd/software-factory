"""Ask for what factory.toml needs, write it and check it.

    python3 -m factory setup

What a person isn't asked about is carried over from the file that is there. Without a terminal
nothing is asked: each answer comes from an option, the file that is there or the kit's own default.
No token is asked for, shown or saved.
"""

import argparse
import copy
import datetime
import getpass
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from factory import check, services
from factory.bitbucket import CLOUD_HOST, CLOUD_URL
from factory.config import DEFAULTS, LAUNCHERS, PREFIX, SYSTEMD_CONTROL, derived, with_standards
from factory.version import KIT, hosted_at

ROOT = KIT
ENV_FILE = "~/.config/software-factory/env"
CONTROL = SYSTEMD_CONTROL
GITHUB_API = "https://api.github.com"
APIS = {"github": GITHUB_API, "bitbucket-cloud": CLOUD_URL}
TOKENS = {
    "jira": "JIRA_TOKEN",
    "github": "GITHUB_TOKEN",
    "gitlab": "GITLAB_TOKEN",
    "bitbucket": "BITBUCKET_TOKEN",
    "bitbucket-cloud": "BITBUCKET_TOKEN",
}
TOKENS |= {kind: services.token_env(kind) for kind in (*services.TICKETS, *services.CODE) if kind not in TOKENS}
OPTIONS = {
    "code": "where the code is: gitlab, github, bitbucket (Data Center) or bitbucket-cloud",
    "code-url": "the code tool's address",
    "tickets": "where the tickets are: jira, github or gitlab",
    "tickets-url": "the ticket tool's address",
    "issues": "the one repo that holds every ticket, as owner/repo",
    "project": "the key prefix of the tickets in that repo",
    "projects": "the Jira projects to take tickets from",
    "user": "your username where the tickets are",
    "people": "other usernames of yours whose comments may approve (Bitbucket Cloud: your account's uuid)",
    "repos": "the repos to work on, as name=path, separated by commas",
    "branch-only": "the repos that get a branch and no merge request, or a group of them, such as team/contractors/",
    "launcher": "how agents are started: local or systemd",
    "max-agents": "how many agents may run at once",
    "work-model": "the default model that builds, by its ID",
    "review-model": "the default model that reviews, by its ID",
}
NAME = re.compile(r"[A-Za-z0-9._-]+")
PATH = re.compile(r"[\w.~-]+(/[\w.~-]+)+")


class Refused(Exception):
    pass


def _word(value: str) -> str:
    return "" if value and not re.search(r"[\s<>]", value) else "it can't hold spaces or < >"


def _url(value: str) -> str:
    try:
        parts = urlsplit(value)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            return "it should be an address that starts with https://"
    except ValueError:
        return "it can't be read as an address"
    if "@" in parts.netloc or parts.query or parts.fragment:
        return "leave out any user, password, token, ? and #"
    return ""


def _count(value: str) -> str:
    return "" if value.isdecimal() and int(value) > 0 else "it should be a whole number, 1 or more"


def _one_of(*choices: str) -> Callable[[str], str]:
    return lambda value: "" if value in choices else f"it should be one of {', '.join(choices)}"


def _listed(value: str) -> list[str]:
    return [one.strip() for one in value.split(",") if one.strip()]


def _names(value: str) -> str:
    return "" if all(not _word(one) for one in _listed(value)) else "it should be names, separated by commas"


@dataclass
class Asker:
    given: dict[str, str | None]
    ask: Callable[[str], str]
    interactive: bool
    asked: set[str] = field(default_factory=set)

    def __call__(
        self,
        option: str,
        *,
        current: object = None,
        default: str | None = None,
        suggest: Callable[[], str] = lambda: "",
        valid: Callable[[str], str] = _word,
    ) -> str:
        """The answer to one option. `current` is what the file has; `default` is the kit's own, "" if optional.

        `suggest` is a guess, which only a person is offered.
        """
        self.asked.add(option)
        optional = default == ""
        kept = "" if current is None else str(current)
        if kept and not valid(kept):
            default = kept
        else:
            kept = ""

        def wrong(value: str) -> str:
            if not value:
                return "" if optional else "an answer is needed"
            return valid(value)

        typed = self.given.get(option)
        if typed is not None:
            value = "" if typed.strip() == "none" else typed.strip()
            if why := wrong(value):
                raise Refused(f"--{option}: {why}")
            return value
        if not self.interactive:
            if default is None:
                raise Refused(f"--{option} is needed without a terminal: {OPTIONS[option]}")
            return default
        guess = kept or suggest() or default or ""
        if guess and valid(guess):
            guess = ""
        more = ", none for none" if optional and guess else ""
        while True:
            typed = self.ask(f"{OPTIONS[option].capitalize()}{more}{f' [{guess}]' if guess else ''}: ").strip()
            value = "" if typed == "none" else typed or guess
            if not (why := wrong(value)):
                return value
            print(f"Not that: {why}.")


def _said(*command: str) -> str:
    """What a program that may be missing or signed out prints, or ""."""
    if not shutil.which(command[0]):
        return ""
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return ""
    return done.stdout.strip() if done.returncode == 0 else ""


def _username(kind: str, url: str) -> str:
    host = (urlsplit(url).hostname or "").removeprefix("api.")
    at = ("--hostname", host) if host and host not in ("github.com", "gitlab.com") else ()
    if kind == "github":
        return _said("gh", "api", "user", "-q", ".login", *at)
    if kind == "gitlab":
        with suppress(ValueError, LookupError, TypeError):
            return str(json.loads(_said("glab", "api", "user", *at))["username"])
        return ""
    if kind == "bitbucket-cloud":
        return ""
    with suppress(OSError, KeyError):
        return getpass.getuser()
    return ""


def _remotes() -> dict[str, tuple[str, str]]:
    """(host, path) of each repo in repos/, or of the kit when there is none."""
    folders = sorted(path for path in (ROOT / "repos").glob("*") if path.is_dir())
    found = {path.name: home for path in folders if (home := hosted_at(path))}
    kit = hosted_at(ROOT)
    return found or ({kit[1].rsplit("/", 1)[-1]: kit} if kit else {})


def _tool_of(host: str) -> str:
    if host == CLOUD_HOST:
        return "bitbucket-cloud"
    return next((kind for kind in ("github", "gitlab", "bitbucket") if kind in host), "")


def _guess_code() -> str:
    for host, _ in _remotes().values():
        if kind := _tool_of(host):
            return kind
    return "github" if shutil.which("gh") else "gitlab" if shutil.which("glab") else ""


def _guess_url(kind: str) -> str:
    host = next((host for host, _ in _remotes().values() if _tool_of(host) == kind), "")
    if kind == "github":
        return GITHUB_API if host in ("", "github.com") else f"https://{host}/api/v3"
    if kind == "bitbucket-cloud":
        return CLOUD_URL
    return f"https://{host}" if host else ""


def _auto_projects(code: dict) -> dict[str, str]:
    """What the factory adds to [code.projects] by itself: the kit, when the same tool hosts it."""
    found = services.projects({"code": {**code, "projects": {"_": "_/_"}}}, ROOT)
    return {name: path for name, path in found.items() if name != "_"}


def _repos(value: str, known: dict[str, str], named: set[str]) -> dict[str, str | None]:
    """name=path, a path, or a name whose path is known or was never set."""
    found: dict[str, str | None] = {}
    for one in _listed(value):
        name, equals, path = one.partition("=")
        if not equals:
            name, path = (one.rstrip("/").rsplit("/", 1)[-1], one) if "/" in one else (one, known.get(one, ""))
        name, path = name.strip(), path.strip()
        if not NAME.fullmatch(name) or (path and not PATH.fullmatch(path)) or (not path and name not in named):
            raise ValueError("each repo should be name=path, such as portal=web/portal")
        found[name] = path or None
    return found


def gather(asker: Asker, old: dict) -> dict[str, Any]:
    """Every answer. Nothing is written until all of them are in."""
    scope, code, tickets = (old.get(name, {}) for name in ("scope", "code", "tickets"))
    a: dict[str, Any] = {}
    a["code"] = asker("code", current=code.get("kind"), suggest=_guess_code, valid=_one_of(*services.CODE))
    same_code = code.get("kind") == a["code"]
    a["code-url"] = asker(
        "code-url",
        current=code.get("url") if same_code else None,
        default=APIS.get(a["code"]),
        suggest=lambda: _guess_url(a["code"]),
        valid=_url,
    )
    own = a["code"] in services.TICKETS
    a["tickets"] = asker(
        "tickets",
        current=tickets.get("kind"),
        default=a["code"] if own else None,
        suggest=lambda: "" if own else "jira",
        valid=_one_of(*services.TICKETS),
    )
    same_tool = a["tickets"] == a["code"]
    unchanged = (tickets.get("kind") or code.get("kind")) == a["tickets"]
    mine = tickets if unchanged else {}
    if a["tickets"] == "jira" or not same_tool or asker.given.get("tickets-url") is not None:
        a["tickets-url"] = asker(
            "tickets-url",
            current=mine.get("url"),
            default=GITHUB_API if a["tickets"] == "github" else None,
            suggest=lambda: _guess_url(a["tickets"]) if a["tickets"] != "jira" else "",
            valid=_url,
        )
    if a["tickets"] != "jira":
        a["issues"] = asker(
            "issues",
            current=mine.get("issues"),
            default="" if same_tool else None,
            valid=lambda v: "" if PATH.fullmatch(v) else "it should be a repo's path, such as team/tickets",
        )
        if a["issues"]:
            a["project"] = asker("project", current=mine.get("project"), default=PREFIX[a["tickets"]])

    url = a.get("tickets-url") or (a["code-url"] if same_tool else "")
    a["user"] = asker("user", current=scope.get("user"), suggest=lambda: _username(a["tickets"], url))
    if not same_tool or asker.given.get("people") is not None:
        a["people"] = asker(
            "people",
            current=", ".join(scope.get("people", [])),
            default="",
            suggest=lambda: "" if (name := _username(a["code"], a["code-url"])) == a["user"] else name,
            valid=_names,
        )

    listed = dict(code.get("projects", {})) if same_code else {}
    host = {"kind": a["code"], **({"url": a["code-url"]} if a["code-url"] != APIS.get(a["code"]) else {})}
    known = {**_auto_projects(host), **listed}
    named = set(scope.get("repos", []))
    numbered = a["tickets"] != "jira" and not a.get("issues")

    def repos_wrong(value: str) -> str:
        try:
            found = _repos(value, known, named)
        except ValueError as e:
            return str(e)
        if numbered and not all(re.fullmatch(r"[A-Za-z][\w-]*", name) for name in found):
            return "tickets are named after repos, so a name takes letters, digits, _ and - only: use name=path"
        return "" if found else "name at least one repo"

    def repos_guess() -> str:
        return ", ".join(f"{name}={path}" for name, (at, path) in _remotes().items() if _tool_of(at) in (a["code"], ""))

    kept = ", ".join(f"{name}={known[name]}" if name in known else name for name in scope.get("repos", []))
    repos = asker("repos", current=kept if same_code else None, suggest=repos_guess, valid=repos_wrong)
    a["repos"] = _repos(repos, known, named)

    every = {*listed, *a["repos"]}
    a["branch-only"] = asker(
        "branch-only",
        current=", ".join(code.get("branch_only", [])),
        default="",
        valid=lambda v: (
            ""
            if {one for one in _listed(v) if "/" not in one} <= every
            else f"it can name: {', '.join(sorted(every))}, or a group such as team/contractors/"
        ),
    )
    if a["tickets"] == "jira":
        a["projects"] = asker(
            "projects",
            current=", ".join(scope.get("projects", [])) if unchanged else None,
            valid=lambda v: "" if _listed(v) and not _names(v) else "it should be project keys, such as PROJ",
        )

    started = _launcher_of(old)
    a["launcher"] = asker(
        "launcher",
        current=started,
        default="local",
        valid=_one_of("local", "systemd", *(["keep"] if started == "keep" else [])),
    )
    a["max-agents"] = asker(
        "max-agents", current=old.get("supervisor", {}).get("max_agents"), default="1", valid=_count
    )
    models = old.get("agent", {}).get("models", {})
    no_default = None if asker.interactive and not models.get("default") else ""
    a["work-model"] = asker("work-model", current=models.get("work"), default=no_default)
    a["review-model"] = asker("review-model", current=models.get("review"), default=no_default)
    if unused := [f"--{name}" for name in OPTIONS if asker.given.get(name) is not None and name not in asker.asked]:
        raise Refused(f"{', '.join(unused)} can't be used with these tools")
    return a


def _launcher_of(cfg: dict) -> str:
    start = with_standards(cfg)["launcher"].get("start", [])
    return "local" if "factory.local" in start else "systemd" if start[0] == "systemctl" else "keep"


def _put(table: dict, key: str, value: object, default: object = None) -> None:
    """Set one asked-about setting. What the file has stays as written; the kit's default is otherwise left out."""
    if key in table and table[key] == value:
        return
    if value in (None, "", [], default):
        table.pop(key, None)
    else:
        table[key] = value


def _fits(token_env: object, kind: str) -> bool:
    """Whether a variable's name can go on to hold this tool's token: it doesn't name another tool."""
    others = {name.removesuffix("_TOKEN") for name in TOKENS.values() if name != TOKENS[kind]}
    others |= {word for tool, word in PREFIX.items() if tool != kind}
    return not others & set(str(token_env).upper().split("_"))


def _another(old: dict, new: dict, section: str) -> str:
    """The new tool of [code] or [tickets] when it isn't the old one, else ""."""
    was, now = (cfg.get(section, {}).get("kind") or cfg.get("code", {}).get("kind") for cfg in (old, new))
    return now if was != now else ""


def _left_out(old: dict, new: dict) -> list[str]:
    """The old settings that are gone, and under another tool also those that got another value."""
    tables = [(name, table) for name, table in old.items() if isinstance(table, dict) and name != "tracker"]
    found = []
    for name, table in tables:
        now = new.get(name, {})
        sections = ("code", "tickets") if name == "scope" else (name,)
        another = name in ("code", "tickets", "scope") and any(_another(old, new, one) for one in sections)
        for key, value in table.items():
            if key not in now:
                found.append(f"[{name}] {key}")
            elif another and key == "projects" and isinstance(value, dict):
                found += [f"[{name}.{key}] {repo}" for repo, path in value.items() if now[key].get(repo) != path]
            elif another and key != "kind" and now[key] != value:
                found.append(f"[{name}] {key}")
    return found


def settings(old: dict | None, a: dict[str, Any]) -> dict:
    """The new file: the old one, with what was asked about put in. A new one holds only what differs."""
    new = copy.deepcopy(old or {})
    before = old or {}
    new.pop("tracker", None)
    scope, code, tickets, launcher, supervisor, agent = (
        new.setdefault(name, {}) for name in ("scope", "code", "tickets", "launcher", "supervisor", "agent")
    )
    kind, was = a["code"], before.get("code", {}).get("kind")
    ticket_was = before.get("tickets", {}).get("kind") or was
    if was != kind:
        for key in ("url", "projects"):
            code.pop(key, None)
        if not _fits(code.get("token_env", ""), kind):
            del code["token_env"]
    if ticket_was != a["tickets"]:
        stays = ["token_env"] if _fits(tickets.get("token_env", ""), a["tickets"]) else []
        kept = {key: tickets[key] for key in stays if key in tickets}
        tickets.clear()
        tickets.update(kept)
    _put(code, "kind", kind)
    _put(code, "url", a["code-url"], APIS.get(kind))
    _put(code, "branch_only", _listed(a["branch-only"]))

    listed = dict(code.get("projects", {}))
    auto = _auto_projects(code)
    others = listed or any(path and auto.get(name) != path for name, path in a["repos"].items())
    for name, path in a["repos"].items():
        if path and not (others and name not in listed and auto.get(name) == path):
            listed[name] = path
    _put(code, "projects", listed, {})

    _put(tickets, "kind", a["tickets"], kind)
    if "tickets-url" in a:
        _put(tickets, "url", a["tickets-url"], GITHUB_API if a["tickets"] == "github" else None)
    for name in ("repo_field", "default_repos"):
        tickets.pop(name, None)
    if "issues" in a:
        _put(tickets, "issues", a["issues"])
        _put(tickets, "project", a.get("project"), PREFIX[a["tickets"]])

    repos = list(a["repos"])
    _put(scope, "user", a["user"])
    if "people" in a:
        _put(scope, "people", _listed(a["people"]))
    if "projects" in a:
        projects = _listed(a["projects"])
    else:
        projects = [a.get("project") or PREFIX[a["tickets"]]] if a.get("issues") else repos
        had = before.get("scope", {})
        if ticket_was == a["tickets"] and had.get("repos") == repos and set(had.get("projects", [])) <= set(projects):
            projects = had.get("projects") or projects
    bare = {"code": code, "tickets": tickets, "scope": {}}
    usual = derived({**bare, "scope": {"repos": repos}})
    _put(scope, "projects", projects, usual.get("projects"))
    _put(scope, "repos", repos, derived(bare).get("repos"))

    if a["launcher"] != _launcher_of(before):
        for verb in ("start", "stop", "restart"):
            launcher.pop(verb, None)
        if a["launcher"] == "systemd":
            launcher.update(LAUNCHERS["systemd"])
            supervisor.setdefault("control_dir", CONTROL)
    _put(supervisor, "max_agents", int(a["max-agents"]), DEFAULTS["max_agents"])
    models = dict(agent.get("models", {}))
    for role in ("work", "review"):
        _put(models, role, a[f"{role}-model"])
    _put(agent, "models", models, {})

    for name in [name for name, table in new.items() if table == {} and name not in before]:
        del new[name]
    return new


def first_file(path: Path) -> None:
    """A small file with what can be guessed: the code tool, its address, the repos and the user name."""
    cfg: dict[str, Any] = {}
    if kind := _guess_code():
        url = _guess_url(kind)
        code: dict[str, Any] = {"kind": kind}
        if url and url != APIS.get(kind):
            code["url"] = url
        projects = {
            name: found
            for name, (host, found) in _remotes().items()
            if _tool_of(host) in (kind, "") and NAME.fullmatch(name) and PATH.fullmatch(found)
        }
        if projects:
            code["projects"] = projects
        cfg["code"] = code
        if kind in services.TICKETS and (user := _username(kind, url)) and not _word(user):
            cfg["scope"] = {"user": user}
    _write(path, toml(cfg) if cfg else "")


def key_text(name: str) -> str:
    return name if re.fullmatch(r"[A-Za-z0-9_-]+", name) else value_text(name)


def value_text(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False).replace("\x7f", "\\u007f")
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, (datetime.date, datetime.time)):
        return value.isoformat()
    if isinstance(value, dict):
        inner = ", ".join(f"{key_text(k)} = {value_text(v)}" for k, v in value.items())
        return f"{{ {inner} }}" if inner else "{}"
    if isinstance(value, list):
        items = [value_text(v) for v in value]
        short = f"[{', '.join(items)}]"
        return short if len(short) <= 100 else "[\n" + "".join(f"  {item},\n" for item in items) + "]"
    raise TypeError(f"a {type(value).__name__} can't be written as TOML")


def _tables(value: object) -> bool:
    return isinstance(value, list) and bool(value) and all(isinstance(one, dict) for one in value)


def _table(path: list[str], table: dict, header: str) -> list[str]:
    plain = [(k, v) for k, v in table.items() if not isinstance(v, dict) and not _tables(v)]
    nested = [(k, v) for k, v in table.items() if isinstance(v, dict) or _tables(v)]
    lines = [f"{key_text(k)} = {value_text(v)}" for k, v in plain]
    if header and (header.startswith("[[") or plain or not nested):
        lines = [header, *lines]
    blocks = ["\n".join(lines)] if lines else []
    for key, value in nested:
        inner = [*path, key_text(key)]
        name = ".".join(inner)
        if isinstance(value, dict):
            blocks += _table(inner, value, f"[{name}]")
        else:
            for one in value:
                blocks += _table(inner, one, f"[[{name}]]")
    return blocks


def toml(cfg: dict) -> str:
    text = "\n\n".join(_table([], cfg, "")) + "\n"
    if tomllib.loads(text) != cfg:
        raise Refused("The settings can't be written back as they are, so nothing was changed")
    return text


def _write(path: Path, text: str) -> Path | None:
    """Put the text in place in one step, after a copy of what was there."""
    copy_at = None
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, prefix=".factory-", delete=False) as out:
        out.write(text)
    new = Path(out.name)
    try:
        if path.exists():
            number = 1
            copy_at = path.with_name(f"{path.name}.bak")
            while copy_at.exists():
                number += 1
                copy_at = path.with_name(f"{path.name}.bak{number}")
            shutil.copy2(path, copy_at)
            shutil.copymode(path, new)
        os.replace(new, path)
    finally:
        new.unlink(missing_ok=True)
    return copy_at


def env_file() -> dict[str, str]:
    """The NAME=value lines the systemd units load."""
    try:
        lines = Path(ENV_FILE).expanduser().read_text().splitlines()
    except (OSError, UnicodeDecodeError):
        return {}
    pairs = (line.strip().partition("=") for line in lines if not line.lstrip().startswith("#"))
    return {name: value.strip("\"'") for name, equals, value in pairs if equals}


def _tokens(cfg: dict, launcher: str) -> tuple[dict[str, str], list[str]]:
    """What the check needs in its environment, and what to tell the person. No token is in the second."""
    found = env_file() if launcher == "systemd" else {}
    found = {**found, **services.tokens(cfg)}
    said = []
    code = cfg.get("code", {})
    for section in (cfg.get("tickets", {}), code):
        kind = section.get("kind") or code.get("kind")
        name = section.get("token_env") or (kind == code.get("kind") and code.get("token_env")) or TOKENS[kind]
        if launcher == "systemd":
            line = f"The token goes in {ENV_FILE} as {name}=..., readable by you only (chmod 600)."
        elif name in os.environ:
            line = f"{name} is set."
        elif name in found:
            line = "gh is signed in, so no GitHub token is needed."
        else:
            line = f"Set {name} in your shell before you start the factory."
        if line not in said:
            said.append(line)
    return found, said


def _check(path: Path, cfg: dict, launcher: str) -> int:
    found, said = _tokens(cfg, launcher)
    print("\n".join(said))
    print("Checking...", flush=True)
    added = {name: value for name, value in found.items() if name not in os.environ}
    os.environ.update(added)
    try:
        issues = check.find(path)
    finally:
        for name in added:
            del os.environ[name]
    for one in issues:
        print(f"- {one['text']}. {one['fix']}")
    broken = [one for one in issues if not check.warning(one)]
    if broken:
        print(f"{len(broken)} to fix. To try again, run this once more.")
        return 1
    print("The setup works.")
    if launcher == "local":
        print("Start the factory: python3 -m factory")
    elif launcher == "systemd":
        print('Start it as docs/isolated-environment.md says under "Running the supervisor", from step 3.')
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python3 -m factory setup",
        description=(
            "Ask for the settings, write factory.toml and check it. Each answer can be an option instead; "
            '"none" clears an optional one.'
        ),
    )
    parser.add_argument("--config", default="factory.toml", help="the file to write")
    parser.add_argument("--replace", action="store_true", help="replace a file that is there, and keep a copy")
    for option, what in OPTIONS.items():
        parser.add_argument(f"--{option}", dest=option, help=what)
    return parser


def main(argv: list[str] | None = None, ask: Callable[[str], str] = input, interactive: bool | None = None) -> int:
    args = vars(_parser().parse_args(argv))
    if interactive is None:
        interactive = sys.stdin.isatty()
    path = Path(args["config"]).resolve()
    try:
        if path in {example.resolve() for example in check.EXAMPLE.parent.glob("*.example.toml")}:
            raise Refused(f"{path.name} is the kit's own example, so it stays as it is. Leave out --config")
        old = None
        if path.exists():
            try:
                old = tomllib.loads(path.read_text(encoding="utf-8"))
            except (tomllib.TOMLDecodeError, UnicodeDecodeError) as e:
                raise Refused(f"{path.name} can't be read, so it stays as it is. Fix it or move it away: {e}") from e
            if not args["replace"]:
                if not interactive:
                    raise Refused(f"{path.name} is there already. --replace changes it and keeps a copy")
                if ask(f"{path.name} is there already. Replace it, keeping a copy? [y/N]: ").strip().lower() not in (
                    "y",
                    "yes",
                ):
                    print("Nothing was changed.")
                    return 1
        answers = gather(Asker(args, ask, interactive), old or {})
        new = settings(old, answers)
        text = toml(new)
        copy_at = _write(path, text)
    except (KeyboardInterrupt, EOFError):
        print("\nStopped. Nothing was written.")
        return 1
    except Refused as e:
        print(f"{e}.", file=sys.stderr)
        return 1
    except OSError as e:
        print(f"{path} can't be written: {e.strerror}. Nothing was changed.", file=sys.stderr)
        return 1
    print(f"\nWrote {path.name}." + (f" The one before it is {copy_at.name}." if copy_at else ""))
    if old and "tracker" in old:
        print("Left out [tracker]: the factory refuses a file that has it, now that [tickets] and [code] replace it.")
    if old and (gone := _left_out(old, with_standards(new))):
        print(f"Left out, because your answers replace them: {', '.join(gone)}. The copy has them.")
    for section in ("code", "tickets"):
        if old and (kind := _another(old, new, section)) and (name := new.get(section, {}).get("token_env")):
            print(f"Kept [{section}] token_env: what {name} holds is now sent to {kind}. Put a {kind} token in it.")
    return _check(path, new, answers["launcher"])
