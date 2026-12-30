"""Plans: tickets drawn as boxes with arrows between them, before the tracker has any of them.

A plan is the person's, so it is kept beside their settings. What an agent suggests for one is kept in the state
folder, and becomes part of the plan only when the person takes it.
"""

import json
import re
import secrets
import time
from collections.abc import Callable, Iterable
from contextlib import suppress
from graphlib import CycleError, TopologicalSorter
from pathlib import Path
from typing import Any, NotRequired, TypedDict, cast

from factory import diagrams, turns
from factory.attention import nothing_left
from factory.ci import ci_id
from factory.diagrams import Diagram
from factory.new_ticket import TEXT_CHARS, TITLE_CHARS
from factory.states import CLOSED, IN_PROGRESS, MERGED, NEXT, NOT_MADE, PAUSED, READY, UNLISTED, WAITS
from factory.store import (
    MERGED as MERGED_REASON,
)
from factory.store import (
    MERGED_OPEN,
    explore_path,
    finished,
    locked,
    plans_dir,
    read_record,
    read_up_next,
    read_watch,
    tracked,
    write_atomic,
)
from factory.tracker import ANY_REPO, Scope, ServiceError, Tracker
from factory.tracker import READY as READY_LABEL

PREFIX = "PLANNING-"
NAME_CHARS = 80
MOST_BOXES = 100
MOST_REPOS = 8
SAY_CHARS = 500
PART_CHARS = 200
WANT_CHARS = 8_000
UNNAMED = "New Project"
FARTHEST = 20_000
ID = re.compile(r"[a-z0-9]{1,16}")


class Box(TypedDict):
    """A ticket of a plan. `ticket` is its key once it is made, and `linked` the blockers its tracker knows of."""

    id: str
    title: str
    text: str
    done: str
    repo: str
    x: int
    y: int
    ticket: NotRequired[str]
    linked: NotRequired[list[str]]
    ready: NotRequired[bool]
    part: NotRequired[str]
    diagrams: NotRequired[list[Diagram]]


class Want(TypedDict):
    """What a person asked a draft for. `repos` empty: the agent picks. `named`: the person gave the name."""

    text: str
    repos: list[str]
    named: bool


class Plan(TypedDict):
    """`links` holds [first, then]: the second starts once the first is merged. `seen` counts the saves. While it is
    `going`, the factory claims its tickets by itself. `before` is what Undo goes back to, while a draft is untouched.
    """

    id: str
    name: str
    at: float
    seen: int
    boxes: list[Box]
    links: list[list[str]]
    going: NotRequired[bool]
    description: NotRequired[str]
    architecture: NotRequired[str]
    want: NotRequired[Want]
    finished: NotRequired[float]
    before: NotRequired[dict]
    diagrams: NotRequired[list[Diagram]]


class Suggestion(TypedDict):
    """What an agent found out about one box, or a ticket it thinks is missing."""

    id: str
    title: str
    text: str
    done: str
    repo: str
    why: str
    new: bool
    part: NotRequired[str]
    diagrams: NotRequired[list[Diagram]]


class Explored(TypedDict, total=False):
    """`asked` is there until a run has ended, with the boxes it is about in `only` (none: all of them) and the
    person's line in `say`. `links` are arrows to add.

    A run for a whole `draft` leaves its `result` here until it is moved into the plan, and `made` says it was."""

    asked: float
    only: list[str]
    say: str
    at: float
    error: str
    tickets: list[Suggestion]
    links: list[list[str]]
    questions: list[str]
    draft: bool
    result: dict
    made: bool
    diagrams: list[Diagram]


def lock(control: str | Path) -> Any:
    return locked(plans_dir(control) / "plans.lock")


def running_lock(state: str | Path, plan: str) -> Any:
    """Held for as long as the plan's run lives; False when it already does."""
    return locked(explore_path(state, plan).with_suffix(".lock"), wait=False)


def running(state: str | Path, plan: str) -> bool:
    with running_lock(state, plan) as mine:
        return not mine


def _path(control: str | Path, plan: str) -> Path:
    if not ID.fullmatch(plan):
        raise SystemExit(f"there is no plan {plan}")
    return plans_dir(control) / f"{plan}.json"


def read(control: str | Path, plan: str) -> Plan:
    try:
        return json.loads(_path(control, plan).read_text())
    except (OSError, ValueError) as e:
        raise SystemExit(f"there is no plan {plan}") from e


def every(control: str | Path) -> list[Plan]:
    """The oldest first. One that can't be read is left out."""
    found = []
    for path in plans_dir(control).glob("[!.]*.json"):
        with suppress(OSError, ValueError):
            found.append(json.loads(path.read_text()))
    return sorted(found, key=lambda one: (one["at"], one["id"]))


def write(control: str | Path, plan: Plan) -> None:
    write_atomic(_path(control, plan["id"]), json.dumps(plan, indent=2) + "\n")


def explored(state: str | Path, plan: str) -> Explored:
    try:
        return json.loads(explore_path(state, plan).read_text())
    except (OSError, ValueError):
        return {}


def write_explored(state: str | Path, plan: str, found: Explored) -> None:
    write_atomic(explore_path(state, plan), json.dumps(found) + "\n")


def in_order(ids: Iterable[str], links: list[list[str]]) -> list[str]:
    """Each after the ones it waits for. Raises ValueError when they wait for each other."""
    sorter: TopologicalSorter[str] = TopologicalSorter({one: () for one in ids})
    for first, then in links:
        sorter.add(then, first)
    try:
        return list(sorter.static_order())
    except CycleError as e:
        raise ValueError("these tickets would wait for each other") from e


def _line(given: object, most: int) -> str:
    return " ".join(str(given or "").split())[:most]


def _text(given: object) -> str:
    return str(given or "").replace("\r\n", "\n").strip()[:TEXT_CHARS]


def _place(given: object) -> int:
    try:
        return max(0, min(FARTHEST, round(float(str(given)))))
    except (ValueError, OverflowError):
        return 0


def _pairs(given: object, ids: Iterable[str]) -> list[list[str]]:
    known = set(ids)
    pairs = [one for one in given if isinstance(one, list) and len(one) == 2] if isinstance(given, list) else []
    kept = [(str(a), str(b)) for a, b in pairs if str(a) in known and str(b) in known and a != b]
    return [list(pair) for pair in dict.fromkeys(kept)]


def clean(given: dict, was: Plan, repos: Iterable[str]) -> Plan:
    """The plan as the page sent it. What is already a ticket keeps its text and what it waits for, but it can be
    made to wait for the ticket that adds its repo's CI."""
    allowed, made = set(repos), {box["id"]: box for box in was["boxes"] if box.get("ticket")}
    boxes: list[Box] = []
    sent = given.get("boxes")
    for one in sent if isinstance(sent, list) else []:
        name = str(one.get("id", "")) if isinstance(one, dict) else ""
        if not ID.fullmatch(name) or any(box["id"] == name for box in boxes):
            raise SystemExit("a ticket of this plan can't be read")
        x, y = _place(one.get("x")), _place(one.get("y"))
        if name in made:
            boxes.append({**made[name], "x": x, "y": y})
            continue
        repo = str(one.get("repo") or "")
        if repo and repo not in allowed:
            raise SystemExit(f"{repo} is not one of the repos in [scope]")
        title = _line(one.get("title"), TITLE_CHARS)
        box = Box(id=name, title=title, text=_text(one.get("text")), done=_text(one.get("done")), repo=repo, x=x, y=y)
        if part := _line(one.get("part"), PART_CHARS):
            box["part"] = part
        if drawings := diagrams.cleaned(one.get("diagrams"), diagrams.MOST_OF_TICKET):
            box["diagrams"] = drawings
        boxes.append(box)
    if len(boxes) > MOST_BOXES:
        raise SystemExit(f"a plan has at most {MOST_BOXES} tickets")
    ids = {box["id"] for box in boxes}
    if gone := [box["ticket"] for name, box in made.items() if name not in ids]:
        raise SystemExit(f"{', '.join(gone)} is already a ticket, so it can't leave the plan")

    def open_to_change(pair: list[str]) -> bool:
        first, then = pair
        return then not in made or (first not in made and first == ci_id(made[then]["repo"]))

    links = [pair for pair in was["links"] if not open_to_change(pair)]
    links += [pair for pair in _pairs(given.get("links"), ids) if open_to_change(pair)]
    try:
        in_order(ids, links)
    except ValueError as e:
        raise SystemExit(str(e)) from e
    name = _line(given.get("name"), NAME_CHARS) or was["name"]
    plan: Plan = {**was, "name": name, "seen": was["seen"] + 1, "boxes": boxes, "links": links}
    plan.pop("before", None)
    if "description" in given:
        plan["description"] = _text(given["description"])
    if "architecture" in given:
        plan["architecture"] = _text(given["architecture"])
    if "diagrams" in given:
        plan["diagrams"] = diagrams.cleaned(given["diagrams"], diagrams.MOST_OF_PROJECT)
    return plan


def add(control: Path, name: str) -> Plan:
    wanted = _line(name, NAME_CHARS)
    if not wanted:
        raise SystemExit("a plan needs a name")
    with lock(control):
        plan = Plan(id=secrets.token_hex(4), name=wanted, at=time.time(), seen=1, boxes=[], links=[])
        write(control, plan)
    return plan


def save(control: Path, given: dict, repos: Iterable[str]) -> Plan:
    with lock(control):
        was = read(control, str(given.get("id", "")))
        if given.get("seen") != was["seen"]:
            raise SystemExit("this plan changed somewhere else. Reload the page")
        plan = clean(given, was, repos)
        write(control, plan)
    return plan


def remove(control: Path, state: Path, plan: str, launcher: Any) -> str:
    """Its run is stopped first: nothing would look after it any more."""
    with lock(control):
        was = read(control, plan)
        if running(state, plan):
            launcher.stop(PREFIX + plan)
        _path(control, plan).unlink()
        explore_path(state, plan).unlink(missing_ok=True)
    made = [box["ticket"] for box in was["boxes"] if box.get("ticket")]
    return f"Deleted {was['name']}." + (f" Its tickets stay: {', '.join(made)}." if made else "")


def repos_of(plan: Plan, repos: Iterable[str]) -> list[str]:
    """Where an agent looks: the repos the plan names, or all of them while a ticket has none yet."""
    allowed = sorted(repos)
    if not plan["boxes"] and (want := plan.get("want")) and want["repos"]:
        return [name for name in allowed if name in want["repos"]]
    named = sorted({box["repo"] for box in plan["boxes"] if box["repo"] in allowed})
    return named if named and all(box["repo"] for box in plan["boxes"]) else allowed


def explore(control: Path, state: Path, plan: str, repos: Iterable[str], only: object = None, say: object = "") -> str:
    found = read(control, plan)
    titled = [box["id"] for box in found["boxes"] if not box.get("ticket") and box["title"]]
    chosen = [one for one in titled if one in only] if isinstance(only, list) else []
    if only and not chosen:
        raise SystemExit("choose a ticket with a title that isn't made yet")
    if not titled:
        raise SystemExit("add a ticket with a title first")
    if len(repos_of(found, repos)) > MOST_REPOS:
        raise SystemExit(f"choose a repo for each ticket. An agent reads at most {MOST_REPOS} repos at once")
    before = explored(state, plan)
    if "asked" in before:
        raise SystemExit("an agent is already planning this. Stop it first")
    wanted: Explored = {**before} if chosen else {}
    wanted.pop("error", None)
    wanted.pop("draft", None)
    wanted.pop("made", None)
    wanted.update({"asked": time.time(), "only": chosen, "say": _line(say, SAY_CHARS)})
    write_explored(state, plan, wanted)
    return "An agent will read the code when one is free. It changes nothing."


def draft(control: Path, state: Path, given: dict, repos: Iterable[str]) -> str:
    """Have an agent draft a whole plan from what a person wants: a new one, or again for one without tickets."""
    allowed = sorted(repos)
    with lock(control):
        if plan_id := str(given.get("id", "")):
            plan = read(control, plan_id)
            if "want" not in plan or plan["boxes"]:
                raise SystemExit("only a described plan with no tickets can be drafted")
            if "asked" in explored(state, plan_id):
                raise SystemExit("an agent is already planning this. Stop it first")
        else:
            text = str(given.get("want") or "").replace("\r\n", "\n").strip()
            if not text:
                raise SystemExit("say what you want first")
            if len(text) > WANT_CHARS:
                raise SystemExit(f"say it in at most {WANT_CHARS} characters")
            picked = given.get("repos")
            picked = [str(one) for one in picked] if isinstance(picked, list) else []
            if unknown := [one for one in picked if one not in allowed]:
                raise SystemExit(f"{unknown[0]} is not one of the repos in [scope]")
            if len(picked or allowed) > MOST_REPOS:
                raise SystemExit(f"choose the repos to look at. An agent reads at most {MOST_REPOS} at once")
            name = _line(given.get("name"), NAME_CHARS)
            want = Want(text=text, repos=picked, named=bool(name))
            plan = Plan(
                id=secrets.token_hex(4), name=name or UNNAMED, at=time.time(), seen=1, boxes=[], links=[], want=want
            )
            write(control, plan)
        write_explored(state, plan["id"], {"asked": time.time(), "draft": True, "only": [], "say": ""})
    return plan["id"]


def tidy(ids: list[str], links: list[list[str]]) -> dict[str, tuple[int, int]]:
    """Where each box is drawn: columns by how many come before it, each near the ones it waits for."""
    column: dict[str, int] = {}
    for one in in_order(ids, links):
        column[one] = max((column[first] + 1 for first, then in links if then == one), default=0)
    rows: dict[str, int] = {}
    placed: dict[str, tuple[int, int]] = {}
    for across in sorted(set(column.values())):
        wanted = {}
        for one in (one for one in ids if column[one] == across):
            before = [rows[first] for first, then in links if then == one]
            wanted[one] = sum(before) / len(before) if before else ids.index(one) / 1000
        for down, one in enumerate(sorted(wanted, key=wanted.__getitem__)):
            rows[one] = down
            placed[one] = (40 + 310 * across, 40 + 144 * down)
    return placed


def _drafted(was: Plan, result: dict) -> Plan:
    if was["boxes"]:
        raise ValueError("the plan got tickets while the agent worked, so the draft was left out")
    places = tidy([box["id"] for box in result["boxes"]], result["links"])
    boxes = [cast(Box, {**box, "x": places[box["id"]][0], "y": places[box["id"]][1]}) for box in result["boxes"]]
    before = {name: was.get(name, "") for name in ("name", "description", "architecture")}
    drawn = was.get("diagrams", [])
    named = "want" not in was or was["want"]["named"]
    return {
        **was,
        "name": was["name"] if named or not result["name"] else result["name"],
        "seen": was["seen"] + 1,
        "description": result["description"],
        "architecture": result["architecture"],
        "diagrams": result.get("diagrams", []),
        "boxes": boxes,
        "links": result["links"],
        "before": {**before, "diagrams": drawn, "boxes": [], "links": []},
    }


def take_drafts(control: Path, state: Path) -> None:
    """Make each finished draft the person's plan. The agent's run can't: it may not write the control folder."""
    for one in every(control):
        if "result" not in explored(state, one["id"]):
            continue
        with lock(control):
            found = explored(state, one["id"])
            if "result" not in found:
                continue
            done: Explored = {"at": time.time(), "draft": True}
            try:
                write(control, _drafted(read(control, one["id"]), found["result"]))
            except ValueError as e:
                done["error"] = str(e)
            else:
                done.update({"made": True, "questions": found["result"]["questions"]})
            write_explored(state, one["id"], done)


def stop(control: Path, state: Path, plan: str, launcher: Any) -> str:
    """What earlier runs suggested stays."""
    read(control, plan)
    found = explored(state, plan)
    if "asked" not in found:
        return "No agent is planning this."
    if running(state, plan):
        launcher.stop(PREFIX + plan)
    del found["asked"]
    found.pop("result", None)
    write_explored(state, plan, found)
    return "Stopped."


def body(box: Box, plan: Plan, waits_for: list[str], user: str) -> str:
    """The ticket's text. `Waits for:` is what makes the factory hold it back, whatever the tracker can link."""
    lines = [line.strip().removeprefix("- ") for line in box["done"].splitlines()]
    done = "\n".join(f"- {line}" for line in lines if line)
    drawings = diagrams.markdown(box.get("diagrams", []))
    parts = [box["text"], f"## Acceptance criteria\n\n{done}", *([drawings] if drawings else [])]
    parts += [f"Repo: {box['repo'] or ANY_REPO}"]
    parts += [f"Part of the architecture: {box['part']}"] if box.get("part") else []
    parts += [f"Waits for: {', '.join(waits_for)}"] if waits_for else []
    return "\n\n".join([*parts, f'From the plan "{plan["name"]}", made at {user}\'s request.'])


def _missing(plan: Plan) -> str:
    for box in plan["boxes"]:
        for name, said in (
            ("title", "a title"),
            ("text", "a description"),
            ("done", "acceptance criteria"),
        ):
            if not box.get("ticket") and not box.get(name):
                return f"{box['title'] or 'A ticket'} still needs {said}"
    return ""


def make_tickets(control: Path, plan_id: str, tracker: Tracker, scope: Scope) -> str:
    """Make each box a ticket, those that others wait for first. Safe to run again after a failure."""
    notes = []
    with lock(control):
        plan = read(control, plan_id)
        if not plan["boxes"]:
            raise SystemExit("the plan has no tickets yet")
        if missing := _missing(plan):
            raise SystemExit(missing)
        boxes, projects = {box["id"]: box for box in plan["boxes"]}, sorted(scope.projects)
        plan["seen"] += 1
        plan.pop("before", None)
        made = []
        for name in in_order(boxes, plan["links"]):
            box = boxes[name]
            before = [boxes[first]["ticket"] for first, then in plan["links"] if then == name]
            if not box.get("ticket"):
                project = box["repo"] if box["repo"] in projects else projects[0]
                box["ticket"] = tracker.create(project, box["title"], body(box, plan, before, scope.user))
                write(control, plan)
                made.append(box["ticket"])
            for blocker in before:
                if blocker in box.get("linked", []):
                    continue
                try:
                    tracker.link(box["ticket"], blocker)
                except ServiceError as e:
                    notes.append(f"{box['ticket']} isn't linked to {blocker} ({e.short}). Its text says it waits.")
                else:
                    box.setdefault("linked", []).append(blocker)
            if not box.get("ready"):
                tracker.assign(box["ticket"], scope.user)
                tracker.add_label(box["ticket"], READY_LABEL)
                box["ready"] = True
            write(control, plan)
    said = f"Made {', '.join(made)}." if made else "Every ticket of this plan is already made."
    said += "" if plan.get("going") else " Start them on Execute Plan."
    return " ".join([said, *(["But:", *notes] if notes else [])])


def set_going(control: Path, plan_id: str, going: bool) -> str:
    with lock(control):
        plan = read(control, plan_id)
        if going and not any(box.get("ready") for box in plan["boxes"]):
            raise SystemExit("make its tickets first, on Plan Work")
        plan["going"] = going
        plan.pop("before", None)
        write(control, plan)
    if not going:
        return "Paused. No more of its tickets start by themselves. Started ones keep going."
    return "Started. Each ticket starts once the ones it waits for are merged, and there is room."


def lined(control: str | Path) -> list[str]:
    """The tickets of the plans that are going, those that others wait for first."""
    found = []
    for plan in every(control):
        if plan.get("going"):
            keys = {box["id"]: box["ticket"] for box in plan["boxes"] if box.get("ticket")}
            found += [keys[one] for one in in_order([box["id"] for box in plan["boxes"]], plan["links"]) if one in keys]
    return list(dict.fromkeys(found))


def resting(control: str | Path) -> set[str]:
    """The tickets of the plans that aren't going, which only a person claims."""
    return {
        box["ticket"] for plan in every(control) if not plan.get("going") for box in plan["boxes"] if box.get("ticket")
    }


def before(control: str | Path, state: str | Path) -> dict[str, list[str]]:
    """For each ticket of a plan that is going, the ones drawn before it that aren't merged."""
    going = [plan for plan in every(control) if plan.get("going")]
    merged = _merged(state) if going else set()
    found: dict[str, list[str]] = {}
    for plan in going:
        keys = {box["id"]: box.get("ticket", "") for box in plan["boxes"]}
        for first, then in plan["links"]:
            if keys[first] and keys[then] and keys[first] not in merged:
                found.setdefault(keys[then], []).append(keys[first])
    return found


def _merged(state: str | Path) -> set[str]:
    """The tickets whose every MR is merged, whether or not a person has closed them yet."""
    now = set(tracked(state))
    done = {one["key"] for one in finished(state) if one["reason"] in (MERGED_REASON, MERGED_OPEN)} - now
    for key in now:
        with suppress(OSError, ValueError):
            record = read_record(state, key)
            if nothing_left(Path(state), key, record) and not record.get("unread"):
                done.add(key)
    return done


def let_past(control: str | Path, state: str | Path) -> dict[str, set[str]]:
    """What a ticket of a plan that is going need not wait for any more, though it is still open: it is merged."""
    found: dict[str, set[str]] = {}
    going = [plan for plan in every(control) if plan.get("going")]
    merged = _merged(state) if going else set()
    for plan in going:
        keys = {box["id"]: box.get("ticket", "") for box in plan["boxes"]}
        for first, then in plan["links"]:
            if keys[then] and keys[first] in merged:
                found.setdefault(keys[then], set()).add(keys[first])
    return found


def progress(state: str | Path, plan: Plan) -> dict[str, dict[str, str]]:
    """{box: {state, says, url}}, the state being one of factory.states, and `waits` naming who it waits for."""
    ended = {one["key"]: one for one in finished(state)}
    held, merged = set(tracked(state)), _merged(state)
    listed = {one["key"]: one for one in read_up_next(state)["tickets"]}
    keys, found = {box["id"]: box.get("ticket", "") for box in plan["boxes"]}, {}
    for name, key in keys.items():
        before = [first for first, then in plan["links"] if then == name]
        inside = [keys[first] for first in before]
        waits = [one or "a ticket that isn't made" for one in inside if one not in merged]
        url = ""
        if key in listed:
            url = listed[key]["url"]
            said = [one for one in listed[key]["waits_for"] if one not in merged]
            waits = said if plan.get("going") else list(dict.fromkeys([*said, *waits]))
        waiting = ", ".join(dict.fromkeys(waits))
        if not key:
            how = NOT_MADE, "Not Made"
        elif key in held:
            with suppress(OSError, ValueError):
                url = read_watch(state, key).get("url", "")
            how = (MERGED, "Merged") if key in merged else (IN_PROGRESS, "In Progress")
        elif key in ended:
            url = ended[key]["url"]
            how = (MERGED, "Merged") if key in merged else (CLOSED, "Closed Without Merge")
        elif "going" in plan and not plan["going"]:
            how = PAUSED, "Plan paused"
        elif waits:
            how = WAITS, f"Waits for {waiting}"
        elif key not in listed:
            how = UNLISTED, "Not in Up Next"
        else:
            how = (NEXT, "Next in line") if plan.get("going") else (READY, "Ready")
        found[name] = {"state": how[0], "says": how[1], "url": url}
        if key and waiting and how[0] in (PAUSED, WAITS):
            found[name]["waits"] = waiting
    return found


def done_at(state: str | Path, plan: Plan) -> float | None:
    """When the last of its tickets ended, or None while one is neither merged nor closed."""
    states = progress(state, plan)
    if not states or any(one["state"] not in (MERGED, CLOSED) for one in states.values()):
        return None
    keys = {box.get("ticket") for box in plan["boxes"]}
    return max((one["at"] for one in finished(state) if one["key"] in keys), default=time.time())


def _keep_finish(control: Path, state: Path, plan: str) -> None:
    """Keeps the day a plan finished, and drops it once a ticket is added."""
    with lock(control):
        found = read(control, plan)
        at = done_at(state, found)
        if (at is None) != ("finished" not in found):
            if at is None:
                del found["finished"]
            else:
                found["finished"] = at
            write(control, found)


def tend(control: Path, state: Path, halted: Callable[[list[str]], bool], launcher: Any, repos: Iterable[str]) -> None:
    """Start the runs that were asked for, and end those a halt covers."""
    take_drafts(control, state)
    for plan in every(control):
        with suppress(OSError, ValueError, SystemExit):
            if (done_at(state, plan) is None) != ("finished" not in plan):
                _keep_finish(control, state, plan["id"])
        if "asked" not in explored(state, plan["id"]):
            continue
        key, alive = PREFIX + plan["id"], running(state, plan["id"])
        if halted(repos_of(plan, repos)):
            if alive:
                launcher.stop(key)
        elif not alive and not turns.line(state):
            launcher.start(key)


def command(given: dict, control: Path, state: Path, scope: Scope, tracker: Tracker, launcher: Any) -> str:
    do, plan = given.get("do"), str(given.get("id", ""))
    if do == "new":
        return add(control, str(given.get("name", "")))["id"]
    if do == "save":
        return str(save(control, given, scope.repos)["seen"])
    if do == "delete":
        return remove(control, state, plan, launcher)
    if do == "draft":
        return draft(control, state, given, scope.repos)
    if do == "explore":
        return explore(control, state, plan, scope.repos, given.get("only"), given.get("say", ""))
    if do == "stop":
        return stop(control, state, plan, launcher)
    if do == "forget":
        read(control, plan)
        explore_path(state, plan).unlink(missing_ok=True)
        return "Cleared the suggestions."
    if do == "make":
        return make_tickets(control, plan, tracker, scope)
    if do in ("start", "pause"):
        return set_going(control, plan, do == "start")
    raise SystemExit("plan does new, draft, save, delete, explore, stop, forget, make, start or pause")
