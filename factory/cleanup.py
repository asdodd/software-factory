"""Delete what a closed ticket left behind, by fixed rules. Whatever can't be shown to be safe is kept.

A commit is safe when it is on the repo's target branch, or in the head of a merged MR whose work counts.
The agent could have changed a clone's settings, which can name programs to run. So a bare repo of the
factory's own fetches the clone's refs, and reads its files with its own settings and a copy of the index.
In the clone itself, git only answers that fetch and ls-remote.
"""

import fnmatch
import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from factory.mirror import git, origin, shared
from factory.store import Finished, Kept, computer, left_to_do, save_cleanup
from factory.tracker import MergeRequest, ServiceError, Tracker, mr_repo
from factory.workspaces import CLONE_SECONDS, source_of

PERSONAL = (
    ".env",
    ".env.*",
    ".envrc",
    "*.pem",
    "*.key",
    "id_rsa*",
    "id_ed25519*",
    "credentials*",
    "secrets*",
    "*.local",
    "*.local.*",
)
EXAMPLES = (".env.example",)
DEPENDENCIES = ("node_modules", "site-packages")
OTHER_COMPUTER = "it is on another computer; delete it there"
LINK = "it is reached through a link, so it was left alone"


@dataclass
class Result:
    deleted: list[str] = field(default_factory=list)
    kept: list[Kept] = field(default_factory=list)

    def keep(self, what: str, why: str, where: str | None = None) -> None:
        self.kept.append(Kept(what=what, computer=computer() if where is None else where, why=why))


def _run(*args: str | Path) -> str:
    done = git(*args, seconds=CLONE_SECONDS)
    done.check_returncode()
    return done.stdout


class _Repo:
    """What the host and a fresh fetch say about one repo, in a bare repo that lasts for one Clean Up."""

    def __init__(
        self, home: Path, source: Path | None, url: str, name: str, host: Tracker | None, key: str, target: str = ""
    ):
        self.home, self.name, self.url, self.host, self.key = home, name, url, host, key
        self.own = re.compile(rf"ai/{re.escape(key)}(-\d+)?")
        self._mrs: dict[str, list[MergeRequest]] = {}
        self._counted: dict[tuple[int, str], bool] = {}
        _run("init", "-q", "--bare", home)
        if source:
            (home / "objects" / "info" / "alternates").write_text(f"{(shared(source) / 'objects').resolve()}\n")
        theirs = f"refs/heads/{target}" if target else "HEAD"
        self.run("fetch", "-q", "--no-tags", "--", url, f"+{theirs}:refs/target", "+refs/heads/*:refs/origin/*")
        head = self.run("ls-remote", "--symref", "--", url, "HEAD").splitlines()[0]
        self.target = target or head.removeprefix("ref: refs/heads/").split("\t")[0]

    def run(self, *args: str | Path) -> str:
        return _run("-C", self.home, *args)

    def commit(self, name: str) -> str:
        """The commit a name stands for, or nothing when it isn't one."""
        if not name:
            return ""
        return git("-C", self.home, "rev-parse", "-q", "--verify", f"{name}^{{commit}}").stdout.strip()

    def within(self, commit: str, tips: Iterable[str]) -> bool:
        return not self.run("rev-list", "-n1", commit, "--not", *tips).strip()

    def mrs(self, branch: str) -> list[MergeRequest]:
        if branch not in self._mrs:
            self._mrs[branch] = self.host.mrs_from(self.name, branch) if self.host else []
        return self._mrs[branch]

    def head_of(self, mr: MergeRequest) -> str:
        """The MR's head, fetched if no branch holds it any more."""
        for ref in (mr.sha, f"refs/pull/{mr.number}/head", f"refs/merge-requests/{mr.number}/head"):
            if self.commit(mr.sha):
                break
            git("-C", self.home, "fetch", "-q", "--no-tags", "--", self.url, ref, seconds=CLONE_SECONDS)
        return self.commit(mr.sha)

    def counts(self, mr: MergeRequest) -> bool:
        """Whether a merged MR's work is safe. One merged into another ai/ branch needs that branch to have landed."""
        key = (mr.number, mr.branch)
        if key not in self._counted:
            self._counted[key] = False
            self._counted[key] = self._landed(mr)
        return self._counted[key]

    def _landed(self, mr: MergeRequest) -> bool:
        head = self.head_of(mr) if mr.state == "merged" else ""
        if not head:
            return False
        if mr.base and (mr.base == self.target or not mr.base.startswith("ai/")):
            return True
        if self.within(head, ["refs/target"]):
            return True
        if not mr.base:
            return False
        parents = [p for p in self.mrs(mr.base) if p.state == "merged"]
        merged = self.commit(mr.merge_sha)
        if not merged:
            return False
        if self.within(merged, ["refs/target"]):
            return True
        return any(self.counts(p) and self.within(merged, [self.head_of(p)]) for p in parents)

    def held_elsewhere(self, ref: str) -> list[str]:
        """What else keeps the commit of a clone's copy of a host branch. Nothing for the ticket's own branches."""
        branch = ref.split("/", 2)[-1]
        if self.own.fullmatch(branch):
            return []
        others = [f"refs/origin/{name}" for name, _ in _refs(self, "refs/origin") if not self.own.fullmatch(name)]
        return [*others, *(self.head_of(mr) for mr in self.mrs(branch) if self.counts(mr))]

    def safe_tips(self, branches: Iterable[str]) -> list[str]:
        heads = [self.head_of(mr) for branch in branches for mr in self.mrs(branch) if self.counts(mr)]
        return ["refs/target", *heads]

    def waiting_on(self, branches: Iterable[str]) -> str:
        """The ai/ branch an MR merged into, when that is why its work doesn't count yet."""
        for branch in branches:
            for mr in self.mrs(branch):
                if mr.state == "merged" and mr.base.startswith("ai/") and not self.counts(mr):
                    return mr.base
        return ""


def _not_on_main(repo: _Repo, branches: Iterable[str]) -> str:
    base = repo.waiting_on(branches)
    if base:
        return f"its work merged into {base}, which can't be shown to have reached {repo.target}"
    return f"it has a commit that is on no merged MR and not on {repo.target}"


def _ticket_branches(repo: _Repo, names: Iterable[str]) -> list[str]:
    """Every branch named after the ticket that may have an MR: those seen, and the parts of a stack."""
    key = repo.key
    found = {f"ai/{key}", *(name for name in names if repo.own.fullmatch(name))}
    part = 1
    while repo.mrs(f"ai/{key}-{part}"):
        found.add(f"ai/{key}-{part}")
        part += 1
    return sorted(found)


def _refs(repo: _Repo, prefix: str) -> Iterator[tuple[str, str]]:
    """(name without the prefix, object) of each ref under it."""
    for line in repo.run("for-each-ref", "--format=%(objectname) %(refname)", prefix).splitlines():
        sha, ref = line.split(" ", 1)
        yield ref.removeprefix(f"{prefix}/"), sha


def _git_dir(folder: Path, top: Path) -> Path | None:
    """The folder's own git directory, as long as it is a real one inside the clone."""
    dot = folder / ".git"
    if dot.is_file() and not dot.is_symlink() and folder != top:
        text = dot.read_text().strip()
        dot = folder / text.removeprefix("gitdir: ")
    inside = dot.resolve().is_relative_to(top.resolve() / ".git")
    return dot if dot.is_dir() and not dot.is_symlink() and inside else None


def _dependency(path: str, clone: Path) -> bool:
    """Whether an ignored path is inside a folder of installed dependencies."""
    folders = path.rstrip("/").split("/")[:-1]
    return any(
        folder in DEPENDENCIES or (clone.joinpath(*folders[: depth + 1]) / "pyvenv.cfg").is_file()
        for depth, folder in enumerate(folders)
    )


def _personal(name: str) -> bool:
    return name not in EXAMPLES and any(fnmatch.fnmatch(name.lower(), pattern) for pattern in PERSONAL)


def _why_keep(repo: _Repo, clone: Path, top: Path, safe: list[str], branches: list[str], tags: dict[str, str]) -> str:
    """Why a clone, or a submodule in it, has to stay. Empty when nothing in it could be lost."""
    dot = _git_dir(clone, top)
    if dot is None:
        return "its git folder isn't an ordinary one"
    if any((dot / "worktrees").glob("*")):
        return "it has another worktree"
    for ref, _ in list(_refs(repo, "refs/clone")):
        repo.run("update-ref", "-d", f"refs/clone/{ref}")
    repo.run("fetch", "-q", "--no-tags", "--", clone, "+refs/*:refs/clone/*", "+HEAD:refs/clone-head")
    refs = dict(_refs(repo, "refs/clone"))
    if "stash" in refs:
        return "it has a stash"
    for ref, sha in [*refs.items(), ("HEAD", repo.run("rev-parse", "refs/clone-head").strip())]:
        if ref.startswith("tags/") and tags.get(ref.removeprefix("tags/")) == sha:
            continue
        commit = repo.commit(sha)
        held = safe
        if commit and ref.startswith("remotes/") and not repo.within(commit, safe):
            held = [*safe, *repo.held_elsewhere(ref)]
        if not commit or not repo.within(commit, held):
            return _not_on_main(repo, branches)
    repo.run("update-ref", "--no-deref", "HEAD", "refs/clone-head")
    for name in ("index", "info/exclude"):
        (repo.home / name).unlink(missing_ok=True)
        if (dot / name).is_file():
            (repo.home / name).parent.mkdir(exist_ok=True)
            shutil.copy2(dot / name, repo.home / name)
    tree = ("--git-dir", repo.home, "--work-tree", clone, "-c", "core.bare=false", "-C", clone)
    if any(line[0].islower() or line[0] == "S" for line in _run(*tree, "ls-files", "-v").splitlines()):
        return "git was told not to watch some of its files"
    if _run(*tree, "status", "--porcelain", "--untracked-files=all", "--ignore-submodules=all").strip():
        return "it has uncommitted or untracked files"
    ignored = _run(*tree, "ls-files", "-z", "--others", "--ignored", "--exclude-standard").split("\0")
    for path in filter(None, ignored):
        if _dependency(path, clone):
            continue
        if path.endswith("/"):
            return f"it has a repository inside, {path}"
        if _personal(path.rsplit("/", 1)[-1]):
            return f"it has an ignored file that looks like a person's own, {path}"
    staged = _run(*tree, "ls-files", "-s", "-z").split("\0")
    links = [line.split("\t", 1)[1] for line in staged if line.startswith("160000 ")]
    return _why_keep_submodules(repo, clone, top, dot, links)


def _why_keep_submodules(repo: _Repo, clone: Path, top: Path, dot: Path, links: list[str]) -> str:
    checked = []
    for path in links:
        inner = clone / path
        if inner.is_symlink():
            return f"its submodule {path} is a link"
        if not inner.is_dir() or not any(inner.iterdir()):
            continue
        its = _git_dir(inner, top)
        if its is None:
            return f"its submodule {path} can't be checked"
        checked.append(its.resolve())
        url = git("config", "--file", its / "config", "remote.origin.url").stdout.strip()
        with tempfile.TemporaryDirectory() as folder:
            sub = _Repo(Path(folder), None, url, repo.name, None, repo.key)
            pinned = repo.run("rev-parse", f"refs/target:{clone.relative_to(top) / path}").strip()
            git("-C", sub.home, "fetch", "-q", "--no-tags", "--", url, pinned)
            safe = ["refs/target", *filter(None, [sub.commit(pinned)])]
            why = _why_keep(sub, inner, top, safe, [], dict(_tags(url)))
        if why:
            return f"in its submodule {path}, {why}"
    for head in (dot / "modules").rglob("HEAD"):
        module = head.parent
        if (module / "objects").is_dir() and module.resolve() not in checked:
            return "it holds a submodule that isn't checked out"
    return ""


def _tags(url: str) -> Iterator[tuple[str, str]]:
    for line in _run("ls-remote", "--tags", "--refs", "--", url).splitlines():
        sha, ref = line.split("\t")
        yield ref.removeprefix("refs/tags/"), sha


class _CleanUp:

    def __init__(
        self, tickets: Path, state: Path, task: Finished, host: Tracker, scratch: Path, targets: Mapping[str, str]
    ):
        self.targets = targets
        self.tickets = Path(os.path.abspath(tickets))
        self.root = self.tickets.parent
        self.state, self.task, self.host, self.scratch = state, task, host, scratch
        self.key = task["key"]
        self.folder = self.root / "worktrees" / self.key
        self.result = Result()

    def linked(self, path: Path) -> bool:
        """Whether the path, or a folder of the ticket's on the way to it, is a link."""
        while path != self.root and path != path.parent:
            if path.is_symlink():
                return True
            path = path.parent
        return False

    def remove(self, path: Path) -> None:
        """Delete a folder that was shown to be safe. It is set aside first, so a Clean Up that stops can finish."""
        aside = path.with_name(f".deleting-{path.name}")
        self.task["deleting"] = sorted({*self.task.get("deleting", []), aside.name})
        save_cleanup(self.state, self.task)
        path.rename(aside)
        shutil.rmtree(aside)
        self.result.deleted.append(str(path))

    def finish_removing(self) -> None:
        for name in self.task.get("deleting", []):
            aside = self.folder / name
            if aside.is_dir() and not self.linked(aside):
                try:
                    shutil.rmtree(aside)
                    self.result.deleted.append(str(self.folder / name.removeprefix(".deleting-")))
                except OSError as e:
                    self.result.keep(str(aside), f"it could not be deleted ({type(e).__name__})")

    def repos(self) -> list[str]:
        here = [p.name for p in self.folder.iterdir()] if self.folder.is_dir() and not self.linked(self.folder) else []
        named = [*self.task["repos"], *map(mr_repo, self.task["mrs"])]
        here = [name for name in here if (self.folder / name).is_dir()]
        return list(dict.fromkeys([*named, *(name for name in sorted(here) if not name.startswith("."))]))

    def repo(self, name: str) -> None:
        clone = self.folder / name
        there = clone.exists() and not self.linked(clone)
        source = source_of(self.root, name)
        try:
            if source is None:
                raise ServiceError(f"{name} isn't in repos/")
            url = origin(source)
            repo = _Repo(
                Path(tempfile.mkdtemp(dir=self.scratch)),
                source,
                url,
                name,
                self.host,
                self.key,
                self.targets.get(name, ""),
            )
            lines = repo.run("ls-remote", "--heads", "--", url).splitlines()
            heads = {ref.removeprefix("refs/heads/"): sha for sha, ref in (line.split("\t") for line in lines)}
            local = []
            for at in (source, clone) if there else (source,):
                if _git_dir(at, at) is not None:
                    listed = git("ls-remote", "--heads", at).stdout.splitlines()
                    local += [line.split("\t")[1].removeprefix("refs/heads/") for line in listed]
            branches = _ticket_branches(repo, [*heads, *local])
            safe = repo.safe_tips(branches)
        except (OSError, ValueError, KeyError, subprocess.SubprocessError, ServiceError) as e:
            why = f"it could not be checked ({getattr(e, 'short', type(e).__name__)})"
            if there:
                self.result.keep(str(clone), why)
            self.result.keep(f"branch ai/{self.key} in {name}", why, "")
            return
        if there:
            self.clone(repo, clone, safe, branches)
        if source != self.root:
            self.local_branches(repo, source, branches, safe)
        self.host_branches(repo, heads, branches)

    def clone(self, repo: _Repo, clone: Path, safe: list[str], branches: list[str]) -> None:
        try:
            why = _why_keep(repo, clone, clone, safe, branches, dict(_tags(repo.url)))
            if not why:
                self.remove(clone)
                return
        except (OSError, ValueError, subprocess.SubprocessError, ServiceError) as e:
            why = f"it could not be checked ({type(e).__name__})"
        self.result.keep(str(clone), why)

    def local_branches(self, repo: _Repo, source: Path, branches: list[str], safe: list[str]) -> None:
        for branch in branches:
            sha = git("-C", source, "rev-parse", "-q", "--verify", f"refs/heads/{branch}").stdout.strip()
            if not sha:
                continue
            what = f"branch {branch} in {source}"
            fetched = git("-C", repo.home, "fetch", "-q", "--no-tags", "--", source, f"refs/heads/{branch}")
            if fetched.returncode or not repo.within(sha, safe):
                self.result.keep(what, _not_on_main(repo, branches))
            elif git("-C", source, "branch", "-q", "-D", branch).returncode:
                self.result.keep(what, "it is checked out")
            else:
                self.result.deleted.append(what)

    def host_branches(self, repo: _Repo, heads: dict[str, str], branches: list[str]) -> None:
        mine = [mr for branch in branches for mr in repo.mrs(branch)]
        for branch in branches:
            if branch not in heads:
                continue
            tip, mrs = heads[branch], repo.mrs(branch)
            merged = [mr for mr in mrs if mr.state == "merged"]
            what = f"branch {branch} in {repo.name}"
            if not mrs:
                why = "it never had an MR"
            elif any(mr.state in ("open", "opened") for mr in mrs):
                why = "it has an open MR"
            elif any(mr.state in ("open", "opened") and mr.base == branch for mr in mine):
                why = "an open MR merges into it"
            elif not merged:
                why = "its MR was closed without a merge"
            elif not (matching := [mr for mr in merged if repo.head_of(mr) == tip]):
                why = "it has moved on since its MR was merged"
            elif not any(repo.counts(mr) for mr in matching):
                why = _not_on_main(repo, [branch])
            else:
                ref = f"refs/heads/{branch}"
                push = ("push", "-q", f"--force-with-lease={ref}:{tip}", "--", repo.url, f":{ref}")
                if git("-C", repo.home, *push).returncode == 0:
                    self.result.deleted.append(what)
                    continue
                why = "the code host refused to delete it"
            self.result.keep(what, why, "")

    def run(self) -> Result:
        here, todo = computer(), self.tickets / self.key / "CLEANUP.md"
        if "todo" not in self.task:
            self.task["todo"] = [] if self.linked(todo) else left_to_do(todo)
            save_cleanup(self.state, self.task)
        if not self.linked(self.folder):
            self.finish_removing()
        elif self.folder.exists():
            self.result.keep(str(self.folder), LINK)
        for name in self.repos():
            clone = self.folder / name
            if clone.exists() and self.linked(clone) and not self.linked(self.folder):
                self.result.keep(str(clone), LINK)
            self.repo(name)
        self.leftovers()
        self.ticket_folder()
        for other, root in self.task.get("clones", {}).items():
            if other != here:
                self.result.keep(f"{root}/worktrees/{self.key}", OTHER_COMPUTER, other)
        return self.result

    def leftovers(self) -> None:
        if self.linked(self.folder) or not self.folder.is_dir():
            return
        known = {kept["what"] for kept in self.result.kept}
        for path in sorted(self.folder.iterdir()):
            if str(path) not in known:
                self.result.keep(str(path), "it isn't a clone the factory can check")
        if not any(self.folder.iterdir()):
            self.folder.rmdir()

    def ticket_folder(self) -> None:
        folder = self.tickets / self.key
        if not folder.exists() and not folder.is_symlink():
            return
        if self.linked(folder):
            self.result.keep(str(folder), LINK)
            return
        try:
            shutil.rmtree(folder)
            self.result.deleted.append(str(folder))
        except OSError as e:
            self.result.keep(str(folder), f"it could not be deleted ({type(e).__name__})")


def clean_up(
    tickets: Path, state: Path, task: Finished, host: Tracker, targets: Mapping[str, str] | None = None
) -> Result:
    """Delete what is safe to delete, and save on the task what was kept. Safe to run again."""
    with tempfile.TemporaryDirectory() as scratch:
        result = _CleanUp(tickets, state, task, host, Path(scratch), targets or {}).run()
    task["kept"] = result.kept
    save_cleanup(state, task)
    return result
