"""Mark Complete and Delete on the To-Dos page: an MR that takes a to-do out of its file, made without an agent.

To-dos of one file go into one MR while it is open, so that they can't conflict with each other. A person merges it.
"""

import json
import os
import re
import secrets
import time
from pathlib import Path
from typing import TypedDict

from factory import services, todo, workspaces
from factory.agent import DEFAULT_AGENT
from factory.config import load_config
from factory.hook import FACTORY_RUN
from factory.mirror import git
from factory.recurring import forget_clones
from factory.remote import CodeHost
from factory.store import closed_todos_path, locked, write_atomic

DONE, DELETE = "done", "delete"
SAID = {DONE: "Marked complete", DELETE: "Deleted"}
WHY = {
    DONE: "A person marked it complete on the board's To-Dos page.",
    DELETE: "A person deleted it on the board's To-Dos page: it is no longer wanted.",
}
MADE_UP = "This board's repos are made up, so no MR was opened. On a real board its link is here."


class Closed(TypedDict):
    """A to-do with an MR that takes it out. Without a number, no MR was opened."""

    how: str
    at: float
    folder: str
    number: int
    url: str


def row(repo: str, name: str, heading: str) -> str:
    """What stands for a to-do on the page and here."""
    return f"{repo}/{name}/{heading}"


def read(state: str | Path) -> dict[str, Closed]:
    try:
        found = json.loads(closed_todos_path(state).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def without(text: str, heading: str) -> str | None:
    """The file's text without that to-do, "" when it was the last one, and None when it isn't there."""
    top, *sections = re.split(r"^(?=## )", text, flags=re.M)
    left = [one for one in sections if one.partition("\n")[0].removeprefix("## ").strip() != heading]
    if len(left) == len(sections):
        return None
    return "".join([top, *left]).rstrip("\n") + "\n" if left else ""


def _plain(heading: str) -> str:
    """Without the sign that makes a tool close `Fix #12`, or act on `KEY-1 #done`, when the MR is merged."""
    return " ".join(heading.replace("#", "").split())


def _text(name: str, closed: list[tuple[str, str]]) -> str:
    listed = "\n".join(f"- {SAID[how]}: {_plain(heading)}" for heading, how in closed)
    why = "\n\n".join(WHY[how] for how in dict.fromkeys(how for _, how in closed))
    return (
        f"## What changed\n\nTakes these out of `{todo.FOLDER}/{name}`:\n\n{listed}\n\n"
        f"## Why\n\n{why} The factory made this MR without an agent.\n\n"
        "## Blast radius\n\n**Door:** two-way. Reverting the commit brings them back.\n\n"
        "**Blast radius:** one notes file. No code changes, and no ticket is closed by it.\n\n"
        "## How verified\n\nThe file was checked with `factory.todo check` after the change, or is gone because "
        "nothing was left in it. No tests were run.\n"
    )


def _git(clone: Path, *args: str) -> str:
    done = git("-C", clone, *args)
    if done.returncode:
        said = (done.stderr or done.stdout).strip().rpartition("\n")[2]
        raise SystemExit(f"git {args[0]} did not work: {said}")
    return done.stdout.strip()


def _take_out(clone: Path, name: str, heading: str, how: str) -> bool:
    """Commit the file without that to-do. False when it is already gone there."""
    path = clone / todo.FOLDER / name
    left = without(path.read_text(encoding="utf-8"), heading) if path.is_file() else None
    if left is None:
        return False
    if left:
        if wrong := todo.problems(name, left):
            raise SystemExit(f"{name} is not in the right format: {'; '.join(wrong)}")
        path.write_text(left, encoding="utf-8")
    else:
        path.unlink()
    _git(clone, "add", "--", f"{todo.FOLDER}/{name}")
    _git(clone, "commit", "-q", "-m", f"{SAID[how]} a to-do: {_plain(heading)}"[:200], "-m", WHY[how])
    return True


def _open_one(host: CodeHost, repo: str, name: str, kept: dict[str, Closed]) -> Closed | None:
    """The MR that is open for another to-do of this file, or for this one."""
    mine = [one for at, one in kept.items() if at.startswith(f"{repo}/{name}/") and one["number"]]
    for one in {one["number"]: one for one in mine}.values():
        if host.find(repo, one["number"]).state == "open":
            return one
    return None


def _publish(cfg: dict, root: Path, repo: str, name: str, heading: str, how: str, kept: dict[str, Closed]) -> Closed:
    host, targets = services.code(cfg), services.targets(cfg)
    there = _open_one(host, repo, name, kept)
    mine = kept.get(row(repo, name, heading))
    if there and mine and mine["number"] == there["number"]:
        raise SystemExit(f"its MR is still open: {there['url']}")
    slug = name.removesuffix("_TODO.md").replace("_", "-").lower()
    folder = there["folder"] if there else f"todo-{slug}-x{secrets.token_hex(3)}"
    branch = f"ai/{folder}"
    forget_clones(root, folder)
    try:
        if not workspaces.make(root, folder, [repo], targets):
            raise SystemExit(f"{repo} isn't in repos/ yet; add it with the workspace skill")
        clone = root / "worktrees" / folder / repo
        base = targets.get(repo) or _git(clone, "rev-parse", "--abbrev-ref", "origin/HEAD").removeprefix("origin/")
        if not _take_out(clone, name, heading, how):
            raise SystemExit(f"it is already gone from {branch if there else base}. The copy here is older")
        _git(clone, "push", "-q", "origin", f"HEAD:refs/heads/{branch}")
    finally:
        forget_clones(root, folder)
    if there:
        before = [
            (at.removeprefix(f"{repo}/{name}/"), one["how"])
            for at, one in kept.items()
            if at.startswith(f"{repo}/{name}/") and one["number"] == there["number"]
        ]
        host.describe(host.find(repo, there["number"]), _text(name, [*before, (heading, how)]))
        return Closed(how=how, at=time.time(), folder=folder, number=there["number"], url=there["url"])
    title = f"{SAID[how]} a to-do: {_plain(heading)}"[:200]
    mr = host.open_mr(repo, branch, base, title, _text(name, [(heading, how)]))
    return Closed(how=how, at=time.time(), folder=folder, number=mr.number, url=mr.url)


def command(config: str, asked: str) -> str:
    """`asked` is JSON: {"repo", "file", "heading", "how": "done" or "delete"}."""
    if os.environ.get(FACTORY_RUN):
        raise SystemExit("only a person closes a to-do here")
    try:
        request = json.loads(asked)
        repo, name, heading, how = (str(request[one]) for one in ("repo", "file", "heading", "how"))
    except (ValueError, KeyError, TypeError) as e:
        raise SystemExit("that isn't a to-do to close") from e
    cfg = load_config(config)
    if how not in SAID or not todo.NAME.fullmatch(name) or repo not in cfg.get("scope", {}).get("repos", []):
        raise SystemExit("that isn't a to-do to close")
    if repo in services.branch_only(cfg):
        raise SystemExit(f"{repo} is in [code] branch_only, so it gets no MR without your asking for one")
    root = Path(cfg.get("agent", {}).get("tickets_dir", DEFAULT_AGENT["tickets_dir"])).resolve().parent
    path = closed_todos_path(cfg["supervisor"]["state_dir"])
    with locked(path.with_suffix(".lock")):
        kept = read(cfg["supervisor"]["state_dir"])
        if services.is_file(cfg):
            one = Closed(how=how, at=time.time(), folder="", number=0, url="")
        else:
            one = _publish(cfg, root, repo, name, heading, how, kept)
        write_atomic(path, json.dumps({**kept, row(repo, name, heading): one}, indent=1) + "\n")
    return f"{SAID[how]}. Merge its MR: {one['url']}" if one["url"] else f"{SAID[how]}. {MADE_UP}"
