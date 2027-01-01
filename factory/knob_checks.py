"""Whether the settings can work: that the repos, projects and people exist, and that no setting cancels another.

It asks the ticket and code tools, and changes nothing. What a tool can't say now is not called wrong.
"""

import http.client
import json
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from typing import Any, TypedDict

from factory import catalog, choosing, git_access, limits, needed, services
from factory.config import load_config
from factory.knobs import KNOBS, MODEL, URL, now, read, standard, with_paths
from factory.remote import NO_REVIEWERS, CodeHost, Issue, Issues, NotFound
from factory.setup import Refused
from factory.tracker import FileTracker, ServiceError

GOOD, UNSURE, BAD = "good", "unsure", "bad"
AT_ONCE = 8
RANKING = "agent.choose.ranking"
SWITCHES = ("agent.choose.by_difficulty", "agent.choose.by_limits")
PEOPLE = ("scope.user", "scope.people", "scope.reviewers", "scope.ignore")
REPOS = ("scope.repos", "code.branch_only")
TOOLS = ("code.kind", "code.url", "tickets.kind", "tickets.url", "tickets.issues")


class Said(TypedDict):
    state: str
    why: str


Found = dict[str, Said]


def _together(parts: Iterable[Said]) -> Said:
    """The worst of them, with each reason once."""
    listed = list(parts)
    state = next((one for one in (BAD, UNSURE) if any(part["state"] == one for part in listed)), GOOD)
    return Said(state=state, why=" ".join(dict.fromkeys(p["why"] for p in listed if p["state"] == state and p["why"])))


def _from_issues(names: dict[str, str], issues: Iterable[Issue], where: str) -> Found:
    """`names` gives what an issue calls each one. An issue about nothing in particular leaves all of them open."""
    found = {name: Said(state=GOOD, why=f"Found on {where}.") for name in names}
    for issue in issues:
        if NO_REVIEWERS in issue["text"]:
            continue
        about = [name for name, called in names.items() if called == issue.get("about")]
        said = Said(state=UNSURE, why=f"Can't check now: {issue['text']}. {issue['fix']}")
        if issue.get("noted"):
            said = Said(state=UNSURE, why=f"{issue['text']}. {issue['fix']}")
        if issue.get("gone"):
            said = Said(state=BAD, why=f"{issue['text']}. {issue['fix']}")
        found |= dict.fromkeys(about if "about" in issue else names, said)
    return found


def _repos(cfg: dict, names: list[str]) -> Found:
    paths = {name: path for name, path in services.projects(cfg).items() if name in names}
    if services.is_file(cfg):
        return {name: Said(state=GOOD, why="") for name in names}
    host = services.code({**cfg, "code": {**cfg["code"], "projects": paths}})
    return _from_issues({name: f"repo {path}" for name, path in paths.items()}, host.problems(), host.name)


def _pushes(cfg: dict, names: list[str]) -> Found:
    """Whether git can use them too. Never wrong enough to refuse a save: signing git in comes after."""
    found = git_access.problems(cfg, names)
    return {one.issue["about"]: Said(state=UNSURE, why=f"{one.issue['text']}. {one.issue['fix']}") for one in found}


def _address(url: str) -> Said:
    """Whether something answers there. No token is sent: a half-typed address can be someone else's."""
    try:
        urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "software-factory"}), timeout=5)
    except urllib.error.HTTPError:
        pass
    except (OSError, ValueError, http.client.HTTPException):
        return Said(state=UNSURE, why="Nothing answers there now.")
    return Said(state=GOOD, why="It answers. The token is tried on your name and repos.")


def _projects(cfg: dict, names: list[str]) -> Found:
    if not names:
        return {}
    if services.is_file(cfg):
        held = FileTracker(cfg["tickets"]["path"]).projects()
        return {
            name: (
                Said(state=GOOD, why="")
                if name in held
                else Said(state=BAD, why=f"No ticket is in {name}. There are tickets in {', '.join(sorted(held))}.")
            )
            for name in names
        }
    tool = services.tickets(cfg)
    return _from_issues({name: f"project {name}" for name in names}, tool.problems(names), tool.name)


def _person(cfg: dict, name: str, setting: str) -> Found:
    """Whether the account `name` is where `setting` uses it: you in the ticket tool, a reviewer in the code tool."""
    tools: list[FileTracker | Issues | CodeHost]
    if not services.is_file(cfg) and not cfg.get("code", {}).get("kind"):
        return {name: Said(state=UNSURE, why="Not checked yet. Set the Code Tool first.")}
    if services.is_file(cfg):
        tools = [FileTracker(cfg["tickets"]["path"])]
    elif setting == "scope.reviewers":
        tools = [services.code(cfg)]
    else:
        tools = [services.tickets(cfg)]
        if setting != "scope.user" and (code := services.code(cfg)).name != tools[0].name:
            tools.append(code)
    known: list[bool | None] = []
    problem = ""
    for tool in tools:
        try:
            known.append(tool.has_user(name))
        except (ServiceError, NotFound) as e:
            known.append(None)
            problem = e.short
        if known[-1]:
            return {name: Said(state=GOOD, why="")}
    where = " or ".join(tool.name for tool in tools)
    if None in known:
        return {
            name: Said(
                state=UNSURE, why=f"Can't check {name} now: {problem or f'{where} does not say who has an account'}."
            )
        }
    return {name: Said(state=BAD, why=f"There is no user {name} on {where}. Give the username, not the full name.")}


def _model(cfg: dict, name: str) -> Found:
    """By the tool's and the provider's own lists, as last read. No model is asked."""
    settings = cfg.get("limits", {})
    offered = {one["model"]: one["source"] for one in catalog.read(cfg["supervisor"]["state_dir"])["models"]}
    listed = [name for name, source in offered.items() if source == catalog.PROVIDER]
    if name in offered:
        return {name: Said(state=GOOD, why="" if name not in listed else "Your provider lists it.")}
    if listed and limits.source(settings) == "anthropic" and name.startswith("claude-"):
        return {name: Said(state=BAD, why=f"Your provider has no {name}. It has {', '.join(listed)}.")}
    return {
        name: Said(
            state=UNSURE, why=f"Not checked. {name} isn't in any model list the factory can read. Try Import Models."
        )
    }


def _guarded(ask: Callable[[], Found], names: Iterable[str]) -> Found:
    try:
        return ask()
    except (ServiceError, NotFound) as e:
        why = e.short
    except (OSError, SystemExit, LookupError, TypeError, ValueError) as e:
        why = str(e)
    return dict.fromkeys(names, Said(state=UNSURE, why=f"Can't check now: {why}."))


def _notes(value: Callable[[str], Any], shown: Callable[[str], str]) -> Found:
    """Settings that are fine alone, and do nothing beside another one."""
    found = {}
    for name, other, clash, why in (
        ("supervisor.max_agents", "supervisor.max_tickets", lambda a, b: a > b, "That limit applies first"),
        ("supervisor.max_per_model", "supervisor.max_agents", lambda a, b: a > b, "That limit applies first"),
        ("agent.quiet_minutes", "agent.max_hold_minutes", lambda a, b: a > b, "That one ends the wait first"),
    ):
        if None not in (value(name), value(other)) and clash(value(name), value(other)):
            found[name] = Said(
                state=UNSURE,
                why=f"This is more than {KNOBS[other].title} ({shown(other)}). {why}.",
            )
    ranked = value(RANKING) or []
    for name in ("agent.models.work", "agent.models.plan", "agent.choose.lowest_model"):
        if ranked and value(name) and value(name) not in ranked and any(map(value, SWITCHES)):
            found[name] = Said(state=UNSURE, why=f"{value(name)} isn't in the Model Ranking.")
    listed = value("scope.repos")
    if listed and (apart := [one for one in value("code.branch_only") or [] if one not in listed and "/" not in one]):
        found["code.branch_only"] = Said(
            state=UNSURE, why=f"The factory doesn't work in {', '.join(apart)}. Add it to Repos too."
        )
    return found


def _branches(cfg: dict, targets: dict[str, list[str]]) -> Found:
    """Whether each repo has the branches that Branches names."""
    tracker, found = services.make_tracker(cfg), {}
    for repo, listed in targets.items():
        there = tracker.branches_of(repo)
        missing = [one for one in listed if one not in there]
        said = Said(state=GOOD, why="")
        if missing:
            said = Said(state=BAD, why=f"{repo} has no branch {', '.join(missing)}.")
        found[repo] = said
    return found


def _groups(groups: dict[str, list[str]], found: Found) -> Found:
    """What each group in Branch Only covers."""
    if not groups or found["code.branch_only"]["state"] != GOOD:
        return {}
    if empty := [name for name, held in groups.items() if not held]:
        why = f"None of your repos is in {', '.join(empty)} yet. Check the spelling."
        return {"code.branch_only": Said(state=UNSURE, why=why)}
    covered = " ".join(f"{name} covers {', '.join(held)}." for name, held in groups.items())
    return {"code.branch_only": Said(state=GOOD, why=covered)}


def _efforts(cfg: dict, value: Callable[[str], Any]) -> Found:
    """Each effort that its model doesn't offer. The program would then run a lower one by itself."""
    known = catalog.efforts(catalog.read(cfg["supervisor"]["state_dir"]))
    found = {}
    for step in choosing.STEPS:
        name, effort = f"agent.efforts.{step}", value(f"agent.efforts.{step}")
        models = {f"agent.models.{one}": value(f"agent.models.{one}") for one in (step, choosing.BUILD)}
        model = models[f"agent.models.{step}"] or models[f"agent.models.{choosing.BUILD}"]
        if effort and model in known and effort not in known[model]:
            runs = choosing.fitting(effort, known[model])
            has = f"It has {', '.join(known[model])}, so it runs at {runs}" if runs else "It has no effort levels"
            found[name] = Said(state=UNSURE, why=f"{model} has no {effort}. {has}.")
    return found


def _switches(values: dict[str, Any], value: Callable[[str], Any]) -> Found:
    """A switch can't be on, or stay on, without what it starts from."""
    on = [name for name in SWITCHES if value(name)]
    lacks = [name for name in ("agent.models.work", "agent.models.review", RANKING) if not value(name)] if on else []
    if not lacks:
        return {}
    said = " and ".join(KNOBS[name].title for name in lacks)
    found = {name: Said(state=BAD, why=f"Set the {said} first.") for name in on if name in values}
    turn_off = " and ".join(KNOBS[name].title for name in on)
    return found | {name: Said(state=BAD, why=f"{turn_off} needs it.") for name in lacks if name in values}


def _lacking(cfg: dict) -> Found:
    """With the settings as they are, only what is needed and missing is wrong for being empty."""
    lacking = {one["setting"]: f"{one['text']}. {one['fix']}" for one in needed.missing(cfg)}
    found = {name: Said(state=BAD, why=why) for name, why in lacking.items()}
    if "scope.projects" not in lacking and not cfg.get("scope", {}).get("projects") and not services.is_file(cfg):
        found["scope.projects"] = Said(state=GOOD, why="")
    return found


def look(cfg: dict, given: dict[str, Any], git: bool = True) -> Found:
    """What holds for each of `given`, typed but not saved, or for every setting as it is when nothing is given."""
    typed = given or {name: now(cfg, knob)[0] for name, knob in KNOBS.items() if knob.when(cfg)}
    values, found = {}, {}
    typed = dict(typed)
    try:
        if "scope.repos" in typed:
            typed["scope.repos"], paths = with_paths(typed["scope.repos"])
            if paths:
                code = cfg.get("code", {})
                cfg = {**cfg, "code": {**code, "projects": {**code.get("projects", {}), **paths}}}
    except Refused as e:
        found["scope.repos"] = Said(state=BAD, why=f"{e}.")
        del typed["scope.repos"]
    known = set(services.projects(cfg))
    if services.is_file(cfg):
        known |= set(cfg.get("scope", {}).get("repos", []))
        for name in [one for one in typed if one in TOOLS]:
            found[name] = Said(state=GOOD, why="")
            del typed[name]
    for name, said in typed.items():
        try:
            values[name] = read(KNOBS[name], said, known)
            found[name] = Said(state=GOOD, why="")
        except Refused as e:
            found[name] = Said(state=BAD, why=f"{e}.")

    def value(name: str) -> Any:
        """None for one that makes no sense."""
        if name in values:
            return values[name] if values[name] is not None else standard(KNOBS[name])
        try:
            return read(KNOBS[name], now(cfg, KNOBS[name])[0], known)
        except Refused:
            return None

    def of(names: Iterable[str]) -> list[str]:
        held = [values.get(name) or [] for name in names]
        return list(dict.fromkeys(one for part in held for one in ([part] if isinstance(part, str) else part)))

    with ThreadPoolExecutor(AT_ONCE) as pool:
        paths_of = services.projects(cfg)
        branches = {one: services.stands_for(one, paths_of) for one in of(["code.branch_only"])}
        named = {
            "scope.repos": of(["scope.repos"]),
            "code.branch_only": [
                one for entry, held in branches.items() for one in held or ([] if "/" in entry else [entry])
            ],
        }
        repos, projects = list(dict.fromkeys(one for held in named.values() for one in held)), of(["scope.projects"])
        parts = [repos[at::AT_ONCE] for at in range(min(AT_ONCE, len(repos)))]
        asked = [pool.submit(_guarded, partial(_repos, cfg, part), part) for part in parts]
        pushes = pool.submit(_guarded, partial(_pushes, cfg, repos), repos) if git and repos else None
        tickets = pool.submit(_guarded, partial(_projects, cfg, projects), projects)
        people = {
            (name, one): pool.submit(_guarded, partial(_person, cfg, one, name), [one])
            for name in PEOPLE
            for one in of([name])
        }
        there = {name: said for part in asked for name, said in part.result().items()}
        if pushes:
            for about, said in pushes.result().items():
                for name in repos:
                    if about in (f"repo {paths_of.get(name)}", name) and there[name]["state"] == GOOD:
                        there[name] = said
        for name in REPOS:
            if named[name]:
                found[name] = _together(there[one] for one in named[name])
        found |= _groups({entry: held for entry, held in branches.items() if "/" in entry}, found)
        if projects:
            found["scope.projects"] = _together(tickets.result().values())
        for name in PEOPLE:
            if of([name]):
                found[name] = _together(people[name, one].result()[one] for one in of([name]))
    for name, said in values.items():
        if KNOBS[name].kind == URL and said:
            found[name] = _address(said)
    for name, typed_model in values.items():
        if typed_model and (KNOBS[name].kind == MODEL or name == RANKING):
            each = [typed_model] if isinstance(typed_model, str) else typed_model
            found[name] = _together(
                said for one in each for said in _guarded(partial(_model, cfg, one), [one]).values()
            )
    if targets := values.get("code.targets"):
        found["code.targets"] = _together(_guarded(partial(_branches, cfg, targets), targets).values())
    for name, said in _lacking(cfg).items():
        empty: tuple[None, str, list] = (None, "", [])
        if name in typed and typed[name] in empty and now(cfg, KNOBS[name])[0] in empty:
            found[name] = said
    found |= {name: said for name, said in _efforts(cfg, value).items() if name in values}
    found |= _switches(values, value)
    for name, note in _notes(value, lambda name: f"{value(name)} {KNOBS[name].unit}".strip()).items():
        if name in values and found[name]["state"] != BAD:
            found[name] = note
    return found


def refusal(config: str, changes: dict[str, Any]) -> str:
    """Why these can't be saved, or "". One that can't be checked now can."""
    wanted = {name: value for name, value in changes.items() if value is not None}
    found = look(load_config(config), wanted, git=False) if wanted else {}
    return " ".join(f"{KNOBS[name].title}: {said['why']}" for name, said in found.items() if said["state"] == BAD)


def asked(said: str) -> dict[str, Any]:
    given = json.loads(said)
    if not isinstance(given, dict) or set(given) - set(KNOBS):
        raise SystemExit("that isn't a setting")
    return given


def command(config: str, said: str) -> str:
    """`said` is JSON, {"supervisor.max_tickets": 7}, or {} for every setting as it is."""
    return json.dumps(look(load_config(config), asked(said)))
