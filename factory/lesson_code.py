"""What code each lesson was read from: to link to the files it names, and to see when they change.

Git runs in the run's fresh clones only before its agent starts. Later checks fetch into bare repos of the factory's
own, which borrow the objects in repos/, as factory.mirror does.
"""

import re
import subprocess
import time
from collections.abc import Mapping
from pathlib import Path
from typing import NamedTuple, TypedDict
from urllib.parse import quote

from factory import teaching, workspaces
from factory.mirror import git, origin, shared
from factory.store import notes_path, write_atomic
from factory.version import REMOTE

CHECK_SECONDS = 86_400
SHOWN_FILES = 8
FENCE = re.compile(r"(^[ \t]*(?:```|~~~).*?^[ \t]*(?:```|~~~)[ \t]*$)", re.MULTILINE | re.DOTALL)
SPAN = re.compile(r"(?<![`\[])`([^`\n]+)`(?![`\]])")
NAMED = re.compile(r"([\w.@+/-]+?)(?::(\d+)(?:-(\d+))?)?")


class Read(TypedDict):
    sha: str
    branch: str
    web: str


class File(TypedDict):
    repo: str
    path: str
    line: str


class Seen(NamedTuple):
    read: Read
    files: list[str]


def _web(url: str) -> str:
    """Where a repo's files are on the web, up to the commit. Nothing for a repo that is only a folder."""
    found = REMOTE.fullmatch(url) if url.startswith(("http", "ssh://", "git@")) else None
    if not found:
        return ""
    host, path = found[1], found[2]
    return f"https://{host}/{path}/{'blob' if 'github' in host else '-/blob'}/"


def look(clones: Mapping[str, Path]) -> dict[str, Seen]:
    seen = {}
    for name, clone in clones.items():
        sha = git("-C", clone, "rev-parse", "HEAD")
        if sha.returncode:
            continue
        head = git("-C", clone, "symbolic-ref", "--short", "refs/remotes/origin/HEAD").stdout.strip()
        listed = git("-C", clone, "ls-files", "-z").stdout
        read = Read(sha=sha.stdout.strip(), branch=head.removeprefix("origin/"), web=_web(origin(clone)))
        seen[name] = Seen(read, [one for one in listed.split("\0") if one])
    return seen


def _find(named: str, seen: Mapping[str, Seen]) -> File | None:
    """The one file a name in a lesson stands for: `repo/path:line`, a path, or the end of one."""
    found = NAMED.fullmatch(named)
    if not found:
        return None
    path, first, last = found[1], found[2], found[3]
    repo, _, rest = path.partition("/")
    where, path = ({repo: seen[repo]}, rest) if repo in seen and rest else (seen, path)
    hits = [(name, path) for name, one in where.items() if path in one.files]
    if not hits and ("/" in path or "." in path):
        hits = [(name, each) for name, one in where.items() for each in one.files if each.endswith(f"/{path}")]
    if len(hits) != 1:
        return None
    line = f"L{first}" if first else ""
    if first and last:
        line += f"-{'L' if 'github' in seen[hits[0][0]].read['web'] else ''}{last}"
    return File(repo=hits[0][0], path=hits[0][1], line=line)


def named(said: str, seen: Mapping[str, Seen]) -> dict[str, File]:
    prose = "".join(FENCE.split(said)[::2])
    found = ((one, _find(one, seen)) for one in SPAN.findall(prose))
    return {name: file for name, file in found if file}


def linked(text: str, note: teaching.Note) -> str:
    """The Markdown with each file it names linked to that file at the commit the lesson was read from."""
    read, files = note.get("read", {}), note.get("files", {})

    def link(found: re.Match) -> str:
        file = files.get(found[1])
        at = read.get(file["repo"]) if file else None
        if not file or not at or not at["web"]:
            return found[0]
        line = f"#{file['line']}" if file["line"] else ""
        return f"[{found[0]}]({at['web']}{at['sha']}/{quote(file['path'])}{line})"

    parts = FENCE.split(text)
    parts[::2] = [SPAN.sub(link, part) for part in parts[::2]]
    return "".join(parts)


def _changed(home: Path, source: Path, read: Read, paths: set[str]) -> list[str]:
    """Which of `paths` differ now on the branch that was read, or every file that does when the lesson named none."""
    if not (home / "HEAD").exists():
        git("init", "-q", "--bare", home).check_returncode()
    (home / "objects" / "info" / "alternates").write_text(f"{(shared(source) / 'objects').resolve()}\n")
    ref = f"refs/heads/{read['branch']}"
    git("-C", home, "fetch", "-q", "--no-tags", "--", origin(source), f"+{ref}:{ref}").check_returncode()
    diff = git("-C", home, "diff", "--no-renames", "--name-only", "-z", read["sha"], ref)
    if diff.returncode:
        return ["its history was rewritten"]
    return sorted(one for one in diff.stdout.split("\0") if one and (not paths or one in paths))


def check(state: str | Path, root: Path) -> None:
    for note in teaching.every(state):
        stale = dict(note.get("stale", {}))
        for repo, read in note.get("read", {}).items():
            source = workspaces.source_of(root, repo)
            if not source:
                continue
            paths = {one["path"] for one in note.get("files", {}).values() if one["repo"] == repo}
            try:
                changed = _changed(notes_path(state) / "git" / repo, source, read, paths)
            except (OSError, subprocess.SubprocessError):
                continue
            if changed:
                stale[repo] = changed[:SHOWN_FILES]
            else:
                stale.pop(repo, None)
        if stale != note.get("stale", {}):
            teaching.mark(state, note["id"], note.get("read", {}), stale)


def watch(state: str | Path, root: Path, halted: bool, now: float | None = None) -> None:
    """Check the lessons against their repos, at most once in CHECK_SECONDS."""
    now = time.time() if now is None else now
    stamp = notes_path(state) / "checked"
    if halted or not any(note.get("read") for note in teaching.every(state)):
        return
    if stamp.exists() and now - float(stamp.read_text() or 0) < CHECK_SECONDS:
        return
    write_atomic(stamp, f"{now}\n")
    check(state, root)
