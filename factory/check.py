"""What is not set up right: the settings, the tokens, and the connections to Jira, GitLab or GitHub.

    python3 -B -m factory.check --config factory.toml

It only reads. The board runs it when it starts and every few minutes, and lists what it finds.
"""

import argparse
import shutil
import sys
import tomllib
import urllib.parse
from collections.abc import Iterator
from pathlib import Path

from factory.agent import DEFAULT_AGENT
from factory.config import load_config
from factory.remote import NotFound, Rest
from factory.tracker import Scope, ServiceError, make_tracker

EXAMPLE = Path(__file__).parent / "factory.example.toml"
THE_EXAMPLE = "This is the example setup, so no real tickets show"
UNREADABLE = "The settings can't be read"
FILLED_IN = ("scope", "tracker", "limits", "agent.models")


def issue(text: str, fix: str) -> dict[str, str]:
    return {"text": text, "fix": fix}


def _placeholders(name: str, value: object) -> Iterator[str]:
    if isinstance(value, dict):
        for key, inner in value.items():
            yield from [name] if key.startswith("<") else _placeholders(f"{name}.{key}", inner)
    elif isinstance(value, list):
        for inner in value:
            yield from _placeholders(name, inner)
    elif isinstance(value, str) and value.startswith("<") and value.endswith(">"):
        yield name


def _settings(cfg: dict) -> Iterator[dict[str, str]]:
    parts = {**cfg, "agent.models": cfg.get("agent", {}).get("models", {})}
    unfilled = dict.fromkeys(n for part in FILLED_IN for n in _placeholders(part, parts.get(part, {})))
    if unfilled:
        yield issue("Some settings still hold a placeholder", f"Fill in {', '.join(unfilled)}.")
    problem = Scope.from_config(cfg["scope"]).problem() if "scope" in cfg else "there is no [scope]"
    if problem:
        yield issue("The factory doesn't know which tickets are yours", f"In [scope]: {problem}.")
    start = cfg.get("launcher", {}).get("start")
    if not start:
        yield issue("Agents can't start", "Set start and stop in [launcher].")
    elif not shutil.which(start[0]):
        yield issue("Agents can't start on this machine", f"[launcher] uses {start[0]}, which isn't installed here.")
    program = {**DEFAULT_AGENT, **cfg.get("agent", {})}["first"][0]
    if not shutil.which(program):
        yield issue("Agents have no program to run", f"[agent] uses {program}, which isn't installed here.")


def _service(name: str, api: Rest, who: str, needed: dict[str, str]) -> Iterator[dict[str, str]]:
    """Whether the service answers and knows us, then whether each thing the settings name is there."""
    try:
        api.call("GET", who)
    except (ServiceError, NotFound) as e:
        yield issue(e.short, f"Check [tracker] {name.lower()} url ({api.url}) and the token in {api.token_env}.")
        return
    for what, path in needed.items():
        try:
            api.call("GET", path)
        except (ServiceError, NotFound) as e:
            yield issue(f"{name} doesn't show {what}", f"{e.short}. Check its name, and that the token can read it.")


def _quoted(path: str) -> str:
    return urllib.parse.quote(path, safe="")


def _connections(cfg: dict) -> Iterator[dict[str, str]]:
    tracker, projects = cfg.get("tracker", {}), cfg.get("scope", {}).get("projects", [])
    kind = tracker.get("kind")
    if kind == "jira+gitlab":
        jira, gitlab, repos = tracker["jira"], tracker["gitlab"], tracker["projects"]
        api = Rest(jira["url"], jira.get("token_env", "JIRA_TOKEN"), name="Jira")
        yield from _service("Jira", api, "/rest/api/2/myself",
                            {f"project {p}": f"/rest/api/2/project/{_quoted(p)}" for p in projects})
        api = Rest(gitlab["url"], gitlab.get("token_env", "GITLAB_TOKEN"), "PRIVATE-TOKEN", "", name="GitLab")
        yield from _service("GitLab", api, "/api/v4/user",
                            {f"repo {name}": f"/api/v4/projects/{_quoted(path)}" for name, path in repos.items()})
    elif kind == "github":
        api = Rest(tracker.get("url", "https://api.github.com"), tracker.get("token_env", "GITHUB_TOKEN"),
                   name="GitHub")
        yield from _service("GitHub", api, "/user", {f"repo {path}": f"/repos/{path}" for path in dict.fromkeys(
            [tracker["issues"], *tracker["projects"].values()])})
    elif kind == "file" and Path(tracker["path"]).exists():
        try:
            make_tracker(tracker).ready(Scope.from_config(cfg.get("scope")))
        except ServiceError as e:
            yield issue(e.short, "")
    else:
        yield issue("Jira and GitLab aren't connected", '[tracker] kind should be "jira+gitlab" or "github".')


def services(path: str | Path) -> list[str]:
    """What the factory has to be connected to."""
    try:
        github = load_config(path).get("tracker", {}).get("kind") == "github"
    except (OSError, ValueError, AttributeError, TypeError):
        github = False
    return [*(["GitHub"] if github else ["Jira", "GitLab"]), "Agents"]


def concerns(name: str, one: dict[str, str]) -> bool:
    """Whether this issue means that this service can't be used."""
    if one["text"] in (THE_EXAMPLE, UNREADABLE) or name in one["text"]:
        return True
    if name == "Agents":
        return "agent.models" in one["fix"]
    return "The tracker's settings" in one["text"] or "tracker." in one["fix"]


def find(path: str | Path) -> list[dict[str, str]]:
    """Every problem, each with its fix. An empty list means the setup works."""
    if Path(path).resolve() == EXAMPLE.resolve():
        return [issue(THE_EXAMPLE,
                      "Copy factory/factory.example.toml to factory.toml, fill it in, and start the board again.")]
    try:
        cfg = load_config(path)
    except (OSError, tomllib.TOMLDecodeError) as e:
        return [issue(UNREADABLE, f"{path}: {e}")]
    found = list(_settings(cfg))
    try:
        found += _connections(cfg)
    except KeyError as e:
        found.append(issue("The tracker's settings are incomplete", f"[tracker] has no {e.args[0]}."))
    except (AttributeError, TypeError):
        found.append(issue("The tracker's settings have the wrong shape", "Compare them with factory.example.toml."))
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check the settings and the connections.")
    parser.add_argument("--config", default="factory.toml")
    found = find(parser.parse_args(argv).config)
    for one in found:
        print(f"{one['text']}. {one['fix']}")
    print(f"{len(found)} issue(s)" if found else "Everything is set up.")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
