"""What is not set up right: the settings, the tokens, and the connections to the ticket and code tools.

    python3 -B -m factory.check --config factory.toml

It changes nothing: the files it tries the guard on are in a temporary folder that it removes. The board runs it
when it starts and every few minutes, and lists what it finds.
"""

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import tomllib
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from factory import services, sign_in
from factory.agent import DEFAULT_AGENT
from factory.config import load_config
from factory.remote import Issue
from factory.tracker import Scope, ServiceError
from factory.version import KIT

EXAMPLE = Path(__file__).parent / "factory.example.toml"
AGENTS = "Agents"
SIGN_IN = {"claude": "run claude in a terminal and type /login", "codex": "run codex login in a terminal"}
MARK = "propri" + "etary"
GUARD_SECONDS = 5
BLOCKED = 2
NO_TESSERACT = "tesseract isn't installed, so the guard can't check screenshots"


def issue(text: str, fix: str, *stops: str) -> Issue:
    return Issue(text=text, fix=fix, stops=list(dict.fromkeys(stops)))


def signed_out(state_dir: str | Path, computer: str) -> list[Issue]:
    """What a run of the agent's program found, so the board needs no command that looks at the account."""
    program = sign_in.read(state_dir).get("program")
    if not program:
        return []
    how = SIGN_IN.get(program, f"sign in to {program} in a terminal")
    wait = sign_in.RETRY_SECONDS // 60
    return [
        issue(
            f"The agent's program, {program}, is signed out",
            f"On {computer}, {how}. Tickets then go on by themselves within {wait} minutes.",
            AGENTS,
        )
    ]


def _placeholders(name: str, value: object) -> Iterator[str]:
    if isinstance(value, dict):
        for key, inner in value.items():
            yield from [name] if key.startswith("<") else _placeholders(f"{name}.{key}", inner)
    elif isinstance(value, list):
        for inner in value:
            yield from _placeholders(name, inner)
    elif isinstance(value, str) and value.startswith("<") and value.endswith(">"):
        yield name


def _branch_only(cfg: dict) -> Iterator[Issue]:
    try:
        listed = services.branch_only(cfg)
    except TypeError as e:
        yield issue("The branch-only repos can't be read", f'{e}, such as branch_only = ["payroll"].')
        return
    known = services.projects(cfg)
    unknown = ", ".join(name for name in listed if name not in known)
    if unknown:
        yield issue(
            f"branch_only names a repo that isn't in [code.projects]: {unknown}",
            "Correct the name in [code] branch_only, or add the repo to [code.projects].",
        )


def _targets(cfg: dict) -> Iterator[Issue]:
    try:
        unknown = ", ".join(name for name in services.targets(cfg) if name not in services.projects(cfg))
    except TypeError as e:
        yield issue("The target branches can't be read", f'{e}, such as portal = "develop".')
        return
    if unknown:
        yield issue(
            f"[code.targets] names a repo that isn't in [code.projects]: {unknown}",
            "Correct the name in [code.targets], or add the repo to [code.projects].",
        )


def _settings(cfg: dict) -> Iterator[Issue]:
    names = services.names(cfg)
    parts = {**cfg, "agent.models": cfg.get("agent", {}).get("models", {})}
    unfilled = {
        part: list(dict.fromkeys(_placeholders(part, parts.get(part, {}))))
        for part in ("scope", "tickets", "code", "limits", "agent.models")
    }
    if any(unfilled.values()):
        stops = {"tickets": names[0], "code": names[-1], "agent.models": AGENTS}
        yield issue(
            "Some settings still hold a placeholder",
            f"Fill in {', '.join(name for held in unfilled.values() for name in held)}.",
            *(stops[part] for part, held in unfilled.items() if held and part in stops),
        )
    problem = Scope.from_config(cfg["scope"]).problem() if "scope" in cfg else "there is no [scope]"
    if problem:
        yield issue("The factory doesn't know which tickets are yours", f"In [scope]: {problem}.")
    yield from _branch_only(cfg)
    yield from _targets(cfg)
    start = cfg.get("launcher", {}).get("start")
    if not start:
        yield issue("Agents can't start", "Set start and stop in [launcher].", AGENTS)
    elif not shutil.which(start[0]):
        yield issue(
            "Agents can't start on this machine",
            f"[launcher] uses {start[0]}, which isn't installed here. Without systemd, use factory.local.",
            AGENTS,
        )
    program = {**DEFAULT_AGENT, **cfg.get("agent", {})}["first"][0]
    if not shutil.which(program):
        yield issue("Agents have no program to run", f"[agent] uses {program}, which isn't installed here.", AGENTS)


def _connections(cfg: dict) -> Iterator[Issue]:
    names = services.names(cfg)
    if services.is_file(cfg):
        try:
            services.make_tracker(cfg).ready(Scope.from_config(cfg.get("scope")))
        except ServiceError as e:
            yield issue(e.short, "", e.service)
        except (KeyError, OSError):
            yield issue("Tickets can't be read", "[tickets] path should name the tickets file.", *names)
        return
    try:
        yield from services.tickets(cfg).problems(cfg.get("scope", {}).get("projects", []))
    except SystemExit as e:
        yield issue("Tickets can't be read", f"{e}.", names[0])
    try:
        yield from services.code(cfg).problems()
    except SystemExit as e:
        yield issue("Code can't be read", f"{e}.", names[-1])


def _guard_command() -> str | None:
    """The guard's command as the agent settings name it, if it runs before both ways of reading a file."""
    try:
        settings = json.loads((KIT / ".claude" / "settings.json").read_text())
        for entry in settings["hooks"]["PreToolUse"]:
            matcher = entry.get("matcher", "")
            if matcher not in ("", "*") and not all(re.fullmatch(matcher, tool) for tool in ("Read", "Bash")):
                continue
            for hook in entry["hooks"]:
                if hook["type"] == "command" and f"{MARK}-guard.py" in hook["command"]:
                    return str(hook["command"])
    except (OSError, ValueError, LookupError, AttributeError, TypeError, re.error):
        pass
    return None


def _reads(file: Path) -> list[tuple[str, dict[str, str]]]:
    """The two ways an agent reads a file, as its tool calls name them."""
    return [("Read", {"file_path": str(file)}), ("Bash", {"command": f"cat {shlex.quote(str(file))}"})]


def _ask_guard(command: str, tool: str, args: dict[str, str], state: Path) -> tuple[int, str]:
    """Run the hook as the agent program does before a tool call: its exit code and what it said."""
    call = {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": args}
    try:
        done = subprocess.run(
            command,
            shell=True,
            cwd=KIT,
            input=json.dumps({**call, "cwd": str(KIT)}),
            capture_output=True,
            text=True,
            errors="replace",
            timeout=GUARD_SECONDS,
            env={**os.environ, "CLAUDE_PROJECT_DIR": str(KIT), f"{MARK.upper()}_GUARD_HOME": str(state)},
        )
    except subprocess.TimeoutExpired:
        return -1, f"no answer in {GUARD_SECONDS} seconds"
    except OSError as e:
        return -1, str(e)
    return done.returncode, done.stderr.strip()


def _guard() -> Iterator[Issue]:
    """Try the guard on two made-up files, one with a marking. Silence alone doesn't show that it ran.

    A script that is missing exits 2 like a block, so only the guard's own words count as one.
    """
    command = _guard_command()
    if command is None:
        yield issue(
            "The guard isn't set up for agents",
            "Put back its PreToolUse hook, for Read and Bash: git restore .claude/settings.json in the factory's"
            " folder.",
            AGENTS,
        )
        return
    with tempfile.TemporaryDirectory() as tmp:
        calls = []
        for name, subject in (("plain", "made-up test"), ("marked", f"{MARK} and confidential")):
            file = Path(tmp) / f"{name}.eml"
            file.write_text(f"Subject: {subject}\n\nMade up to try the guard.\n")
            calls += _reads(file)
        with ThreadPoolExecutor(len(calls)) as pool:
            answers = list(pool.map(lambda call: _ask_guard(command, call[0], call[1], Path(tmp) / "state"), calls))
    blocks = [code == BLOCKED and said.startswith("Blocked by the") for code, said in answers]
    broken = [said for (code, said), block in zip(answers, blocks, strict=True) if code != 0 and not block]
    if broken:
        last = (broken[0].splitlines() or ["nothing"])[-1].strip()
        yield issue(
            "The guard can't start",
            f"It said: {last[:200]}. Check that python3 and bash are installed here, and put its files back with "
            "git restore hooks in the factory's folder.",
            AGENTS,
        )
    elif any(blocks[:2]):
        yield issue(
            "The guard blocks every file",
            f"Agents can't work until it is fixed. It said: {' '.join(answers[blocks.index(True)][1].split())[:300]}",
            AGENTS,
        )
    elif not all(blocks[2:]):
        yield issue(
            "The guard lets marked files through",
            "Stop the factory (python3 -m factory stop), look at git status in its folder, "
            "and put the guard's files back with git restore hooks.",
            AGENTS,
        )


def warning(one: Issue) -> bool:
    """Whether it is only worth knowing: nothing stops, and nothing is checked more often."""
    return one["text"] == NO_TESSERACT


def _tesseract() -> Iterator[Issue]:
    if shutil.which("tesseract"):
        return
    if sys.platform == "darwin":
        command = "brew install tesseract"
    elif shutil.which("dnf"):
        command = "sudo dnf install tesseract"
    else:
        command = "sudo apt-get install tesseract-ocr"
    yield issue(NO_TESSERACT, f"Install it: {command}.")


def used(path: str | Path) -> list[str]:
    """What the factory has to be connected to."""
    try:
        return [*services.names(load_config(path)), AGENTS]
    except (OSError, ValueError, AttributeError, TypeError):
        return [*services.names({}), AGENTS]


def find(path: str | Path) -> list[Issue]:
    """Every problem, each with its fix. An empty list means the setup works."""
    names = used(path)
    guard = list(_guard())
    if Path(path).resolve() == EXAMPLE.resolve():
        return [
            issue(
                "This is the example setup, so no real tickets show",
                "Make factory.toml with python3 -m factory setup, and start the board again.",
                *names,
            ),
            *guard,
        ]
    try:
        cfg = load_config(path)
    except (OSError, tomllib.TOMLDecodeError) as e:
        return [issue("The settings can't be read", f"{path}: {e}", *names), *guard]
    found: list[Issue] = [*guard, *_tesseract()]
    for part in (_settings, _connections):
        try:
            found.extend(part(cfg))
        except (AttributeError, TypeError):
            found.append(
                issue(
                    "The settings have the wrong shape",
                    "Compare them with factory.example.toml and factory.trackers.example.toml.",
                    *names,
                )
            )
    return list({one["text"]: one for one in found}.values())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check the settings and the connections.")
    parser.add_argument("--config", default="factory.toml")
    found = find(parser.parse_args(argv).config)
    for one in found:
        print(f"{one['text']}. {one['fix']}")
    print(f"{len(found)} issue(s)" if found else "Everything is set up.")
    return 1 if any(not warning(one) for one in found) else 0


if __name__ == "__main__":
    sys.exit(main())
