"""The mechanical gates a diff must pass before anything is pushed.

    python3 -B -m factory.gates --repo repos/<name> --base origin/main \\
        --mr tickets/<KEY>/MR.md --run "<test command>"

The protected paths and required MR sections of the repo's profile are read as the target branch has them, so an MR
can't loosen its own checks. Those its branch adds apply at once. A change to protected paths has to be named in the
MR.

In this kit, an MR that changes what agents are told, or which model runs, shows replay scores or says why not.

In this kit, the guard, the gates, the merge rules and the test cases change only when the ticket's text has a
line such as "May change: gates, cases". The ticket is read from the ticket tool, for the branch's key.

A gate the ticket really needs to cross is passed with --allow "<gate>=<reason>",
and the reason is printed. The repo's own commands, the MR sections, the guarded files and the
replay scores can't be allowed.
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Container, Iterable, Iterator
from dataclasses import dataclass
from fnmatch import fnmatch
from pathlib import Path, PurePosixPath
from urllib.parse import quote, urlsplit

from factory import comments, profiles, services, todo
from factory.config import load_config
from factory.github import GitHubIssues
from factory.gitlab import GitLabIssues
from factory.hook import FACTORY_RUN
from factory.remote import Issues, NotFound
from factory.tracker import FileTracker, ServiceError, TicketGone
from factory.version import hosted_at

KIT = Path(__file__).resolve().parent.parent
PR_SKILL = KIT / ".claude" / "skills" / "pr" / "SKILL.md"
IMAGE_CHECK = KIT / "hooks" / ("propri" + "etary-check.sh")
IMAGES = (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".gif", ".bmp")
GUARDED = {
    "guard": ("hooks/*", ".claude/settings.json"),
    "gates": ("factory/gates.py", "factory/comments.py"),
    "merge rules": ("factory/merge_rules.py", ".claude/approvals.yml", ".claude/classifiers/*"),
    "cases": ("evals/cases/*",),
}
MERGE_RULE_PARTS = {
    "AGENTS.md": re.compile(r"^- \*\*Never merge or approve.*?(?=^- |^#|\Z)", re.M | re.S),
    "factory/agent.py": re.compile(
        r"^def fill\(.*?(?=^\S|\Z)|^from factory\.merge_rules .*?$|^(?:def deny\b|deny *=).*?$", re.M | re.S
    ),
}
MAY_CHANGE = re.compile(r"^May change:(.*)$", re.M | re.I)
FENCED = re.compile(r"^(```|~~~).*?^\1", re.M | re.S)
TICKET_BRANCH = re.compile(r"ai/(?P<key>.*?-\d+)(-\d+)?")
TICKET_FOLDER = re.compile(r".+-\d+|recur-.+")
PROGRAM_SECONDS = 60
PROTECTED = (
    ".gitlab-ci.yml",
    ".github/*",
    "Jenkinsfile",
    "CODEOWNERS",
    "*/CODEOWNERS",
    ".ruff.toml",
    "ruff.toml",
    ".eslintrc*",
    "eslint.config.*",
    "pytest.ini",
    "tox.ini",
    "setup.cfg",
    "jest.config.*",
    ".pre-commit-config.yaml",
    ".clang-tidy",
    ".clang-format",
    "mypy.ini",
)
TEST_FILE = re.compile(r"(^|/)tests?/|(^|/)test_[^/]+$|_test\.[^/]+$|\.(test|spec)\.[^/]+$")
DOC_FILE = re.compile(r"\.(md|rst|txt)$")
NOT_DOCS = ("CMakeLists.txt", "requirements*.txt", "constraints*.txt")
NOT_PLANNED = ".software-factory/NOT_PLANNED.md"
SKIP = re.compile(
    r"@pytest\.mark\.skip|@unittest\.skip|pytest\.skip\(|\b(it|describe|test)\.skip\(|\bxit\(|@Disabled"
    r"|\bt\.Skip\(|#\[ignore|\bGTEST_SKIP\(|\bDISABLED_\w+"
)
SUPPRESS = re.compile(
    r"#\s*(noqa|type:\s*ignore|pylint:\s*disable|pyright:\s*ignore|pragma:\s*no cover)|//\s*NOLINT"
    r"|#pragma\s+(warning\s*\(\s*disable|GCC diagnostic ignored|clang diagnostic ignored)"
    r"|eslint-disable|@ts-ignore|@ts-expect-error"
)
DEBUG = re.compile(r"\bbreakpoint\(\)|\bimport pdb\b|\bpdb\.set_trace|\[DEBUG-|\bdebugger;")
BARE_EXCEPT = re.compile(r"^\s*except(\s+\(?(Base)?Exception\)?(\s+as\s+\w+)?)?\s*:\s*(.*)$")
EMPTY_BODY = ("pass", "...", "continue")
EMPTY_CATCH = re.compile(r"catch\s*(\([^)]*\))?\s*\{\s*\}")
BULLET = re.compile(r"\s*([-*+]|\d+\.)\s")
SECTION_ITEM = re.compile(r"\s*- `([^`]+)`\s*")
MOSTLY_COMMENTS = 10
ALWAYS = ("mr sections", "profile rules", "repo commands", "guarded files", "replay scores")
REPLAYED = ("AGENTS.md", ".claude/skills/*", "docs/models.md")
SCORES = re.compile(r"^## Replay scores[ \t]*$(.*?)(?=^## |\Z)", re.M | re.S)
BOTH_SCORES = re.compile(r"^\|.*Before \([0-9a-f]{7,}.*After \([0-9a-f]{7,}.*\n(\|.*\n)*?\| *Total *\|", re.M)
NOT_RUN = re.compile(r"^Not run:[ \t]*[^\s<]", re.M)
KIT_PROFILE = "repo_profiles/*/PROFILE.md"


@dataclass(frozen=True)
class Failure:
    gate: str
    detail: str


@dataclass(frozen=True)
class Change:
    path: str
    status: str
    old_mode: str
    new_mode: str


def git(repo: str, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", repo, *args], check=True, capture_output=True, text=True, errors="replace"
    ).stdout


def changed(repo: str, base: str) -> list[Change]:
    parts = git(repo, "diff", "--raw", "-z", "-M", f"{base}...HEAD").split("\0")
    found = []
    i = 0
    while i < len(parts) - 1:
        old_mode, new_mode, _, _, status = parts[i].lstrip(":").split(" ")
        renamed = status[0] in "RC"
        found.append(Change(parts[i + 2] if renamed else parts[i + 1], status[0], old_mode, new_mode))
        i += 3 if renamed else 2
    return found


def _is_todo(path: str) -> bool:
    return path.startswith(todo.FOLDER + "/")


def _in_the_todo_folder(path: str) -> bool:
    return str(PurePosixPath(path).parent) == todo.FOLDER


def todo_gates(repo: str, changes: Iterable[Change], branch_only: Iterable[str]) -> Iterator[Failure]:
    """The to-do files the diff touches. A branch-only repo has none: they go in this kit."""
    for c in changes:
        if c.status == "D" or not _is_todo(c.path):
            continue
        if Path(repo).resolve().name in branch_only:
            yield Failure("to-do files", f"{c.path} is in a branch-only repo; write it in this kit")
        if not _in_the_todo_folder(c.path):
            yield Failure("to-do files", f"{c.path} is in a folder inside {todo.FOLDER}; put it directly there")
        for said in todo.problems(PurePosixPath(c.path).name, git(repo, "show", f"HEAD:{c.path}")):
            yield Failure("to-do files", f"{c.path}: {said}")


def file_gates(changes: Iterable[Change], protected: Iterable[str]) -> Iterator[Failure]:
    for c in changes:
        name = PurePosixPath(c.path).name
        rule = next((p for p in protected if fnmatch(c.path, p) or fnmatch(c.path, p.rstrip("/") + "/*")), None)
        if rule:
            yield Failure("protected paths", f"{c.path} matches {rule}")
        if c.new_mode == "120000":
            yield Failure("symlinks", c.path)
        if "160000" in (c.old_mode, c.new_mode):
            yield Failure("submodules", c.path)
        if c.status == "D" and TEST_FILE.search(c.path):
            yield Failure("deleted tests", c.path)
        record = c.path == NOT_PLANNED or _in_the_todo_folder(c.path) and name.endswith("_TODO.md")
        if c.status == "A" and DOC_FILE.search(c.path) and not record and not any(fnmatch(name, p) for p in NOT_DOCS):
            yield Failure("new docs", c.path)


def line_gates(diff: str, vendored: Container[str] = ()) -> Iterator[Failure]:
    handler = None
    for path, number, line in comments.added_lines(diff):
        if not comments.markers_for(path):
            continue
        where = f"{path}:{number}: {line.strip()}"
        for gate, pattern in (("skip markers", SKIP), ("suppressions", SUPPRESS), ("debug leftovers", DEBUG)):
            if pattern.search(line):
                yield Failure(gate, where)
        ours = path not in vendored
        if ours and handler == (path, number - 1) and line.strip() in EMPTY_BODY:
            yield Failure("swallowed errors", where)
        caught = BARE_EXCEPT.match(line)
        handler = (path, number) if caught and not caught[4] else None
        if ours and ((caught and caught[4] in EMPTY_BODY) or EMPTY_CATCH.search(line)):
            yield Failure("swallowed errors", where)


def comment_gates(diff: str, repo_name: str = "", vendored: Container[str] = ()) -> Iterator[Failure]:
    for f in comments.check(diff, repo_name, vendored):
        yield Failure("comments", f"{f.path}:{f.line}: {f.reason}: {f.text}")
    code = sum(
        1
        for path, _, line in comments.added_lines(diff)
        if path not in vendored and comments.markers_for(path) and line.strip()
    )
    said = sum(1 for path, *_ in comments.added_comments(diff) if path not in vendored)
    if said >= MOSTLY_COMMENTS and said * 2 > code:
        yield Failure("comments", f"{said} of {code} added code lines are comments")


def churn_gate(repo: str, base: str) -> Iterator[Failure]:
    def touched(*flags: str) -> set[str]:
        rows = [line.split("\t") for line in git(repo, "diff", "--numstat", *flags, f"{base}...HEAD").splitlines()]
        return {path for added, removed, path in rows if (added, removed) != ("0", "0")}

    for path in sorted(touched() - touched("-w", "--ignore-blank-lines")):
        yield Failure("unrelated churn", f"{path}: only whitespace changed")


def _profile_list(profile: str, heading: str) -> list[str]:
    section = re.search(rf"^## {heading}\n(.*?)(?=^## |\Z)", profile, re.S | re.M)
    found = re.findall(r"^- `([^`]+)`", section[1], re.M) if section else []
    return [p for p in found if not p.startswith("<")]


def profile_protected(profile: str) -> list[str]:
    return _profile_list(profile, "Protected paths")


def _section_bullets(profile: str) -> list[str] | None:
    """The bullet lines of the profile's list of required MR sections, or None when it has no such list."""
    block = re.search(r"^## Required MR sections[ \t]*$(.*?)(?=^## |\Z)", profile, re.S | re.M)
    return [line for line in block[1].splitlines() if BULLET.match(line)] if block else None


def profile_sections(profile: str) -> list[str]:
    found = (SECTION_ITEM.fullmatch(line) for line in _section_bullets(profile) or [])
    return [m[1] for m in found if m and not m[1].startswith("<")]


def section_list_problems(profile: str) -> list[str]:
    """What in the list would leave a section unrequired without a word."""
    bullets = _section_bullets(profile)
    if bullets is None:
        return []
    if not bullets:
        return ["the profile's `## Required MR sections` has no bullets"]
    return [
        f"the profile's required section is not one name in backticks: {line.strip()}"
        for line in bullets
        if not SECTION_ITEM.fullmatch(line)
    ]


def _held(repo: str, ref: str) -> str:
    """What ref keeps in repo_profiles/ for the repo itself, as the kit does for its own."""
    return profiles.show(repo, ref, f"repo_profiles/{Path(repo).resolve().name}/PROFILE.md") or ""


def required_sections(repo: str, base: str, listed: Iterable[str], extra: list[str]) -> list[str]:
    """The sections the MR description must have. The branch's profile can add to them and never drop one.

    When the target branch's profile lists none, they are `extra` (--section), else the pr template's.
    """
    target = [
        *profile_sections(profiles.read(repo, base, listed)),
        *profile_sections(_held(repo, base)),
    ]
    required = [*(target or ([] if extra else kit_sections())), *profile_sections(profiles.read(repo, "HEAD", listed))]
    return list({s.lower(): s for s in [*required, *extra]}.values())


def profile_rules(repo: str, base: str, listed: Iterable[str]) -> tuple[list[str], list[tuple[str, str]]]:
    """The protected paths that apply to this diff, and each (path, "removed" or "added") it changes in a profile.

    What the target branch keeps in repo_profiles/ for the repo itself applies too: in the kit's own MR, the
    kit's copy on disk may be the branch under review.
    """
    target = profile_protected(profiles.read(repo, base, listed))
    branch = profile_protected(profiles.read(repo, "HEAD", listed))
    pairs = [(target, branch)]
    for path in git(repo, "diff", "--name-only", "--no-renames", "-z", f"{base}...HEAD").split("\0"):
        if fnmatch(path, KIT_PROFILE):
            before, after = (profile_protected(profiles.show(repo, ref, path) or "") for ref in (base, "HEAD"))
            pairs.append((before, after))
    changed_rules = [
        (path, said)
        for before, after in pairs
        for said, paths in (("removed", set(before) - set(after)), ("added", set(after) - set(before)))
        for path in sorted(paths)
    ]
    return [*target, *profile_protected(_held(repo, base)), *branch], changed_rules


def is_kit(repo: str) -> bool:
    """By where it is or where it comes from, never by a file it has."""
    if Path(repo).resolve() == KIT:
        return True
    home = hosted_at(Path(repo))
    return home is not None and home == hosted_at(KIT)


def _differs(repo: str, base: str, path: str, part: re.Pattern[str]) -> bool:
    """Whether the branch changes what `part` finds in the file."""
    fork = git(repo, "merge-base", base, "HEAD").strip()
    before, after = (part.findall(profiles.show(repo, ref, path) or "") for ref in (fork, "HEAD"))
    return before != after


def guarded_changes(repo: str, base: str) -> dict[str, list[str]]:
    """The guarded files the diff touches, under the word a ticket uses for each kind."""
    paths = git(repo, "diff", "--name-only", "--no-renames", "-z", f"{base}...HEAD").split("\0")
    found = {}
    for name, patterns in GUARDED.items():
        hits = [path for path in paths if any(fnmatch(path, p) for p in patterns)]
        if name == "merge rules":
            hits += [
                path for path, part in MERGE_RULE_PARTS.items() if path in paths and _differs(repo, base, path, part)
            ]
        if hits:
            found[name] = hits
    return found


def may_change(ticket: str) -> set[str]:
    lines = MAY_CHANGE.findall(FENCED.sub("", ticket.replace("\r\n", "\n")))
    return {word.strip(" .`").lower() for line in lines for word in line.split(",")}


def _clone_key(clone: Path) -> str:
    """The ticket whose folder the clone is in, as worktrees/<KEY>/<name>, or ""."""
    folder = clone.resolve().parent
    return folder.name if folder.parent.name == "worktrees" and TICKET_FOLDER.fullmatch(folder.name) else ""


def _settings_file() -> Path:
    """The installation's factory.toml. Never one a flag names, or one inside a ticket's clone: the agent can write
    either, with a made-up ticket behind it."""
    return (KIT.parents[2] if _clone_key(KIT) else KIT) / "factory.toml"


def _with_own_program(issues: Issues, url: str, key: str) -> str | None:
    """The ticket's text through gh or glab, which hold their own sign-in. None when neither applies."""
    if isinstance(issues, GitHubIssues):
        path, number = issues.homes.find(key)
        program, endpoint, field, public = "gh", f"repos/{path}/issues/{number}", "body", "github.com"
    elif isinstance(issues, GitLabIssues):
        path, number = issues.homes.find(key)
        endpoint = f"projects/{quote(path, safe='')}/issues/{number}"
        program, field, public = "glab", "description", "gitlab.com"
    else:
        return None
    if not shutil.which(program):
        return None
    host = (urlsplit(url).hostname or public).removeprefix("api.")
    at = [] if host == public else ["--hostname", host]
    said = subprocess.run(
        [program, "api", endpoint, *at], capture_output=True, text=True, errors="replace", timeout=PROGRAM_SECONDS
    )
    if said.returncode:
        raise ServiceError(f"{program} could not read it", (said.stderr.strip().splitlines() or [""])[-1])
    return json.loads(said.stdout)[field] or ""


def ticket_text(key: str) -> str:
    """The ticket as its tool holds it now. A copy on disk could be the agent's own."""
    settings = _settings_file()
    cfg = load_config(settings)
    if services.is_file(cfg):
        return FileTracker(settings.parent / cfg["tickets"]["path"]).get(key).text
    issues = services.tickets(cfg)
    try:
        return issues.get(key).text
    except ServiceError:
        url = cfg.get("tickets", {}).get("url") or cfg.get("code", {}).get("url", "")
        text = _with_own_program(issues, url, key)
        if text is None:
            raise
        return text


def _asked_for(repo: str) -> tuple[str, set[str], str]:
    """(the ticket of the repo's branch, the kinds it may change, why it can't be read or "")."""
    branch = git(repo, "rev-parse", "--abbrev-ref", "HEAD").strip()
    named = TICKET_BRANCH.fullmatch(branch)
    if not named:
        return "", set(), f"the branch {branch} names no ticket"
    key = named["key"]
    for own in (os.environ.get(FACTORY_RUN, ""), _clone_key(Path(repo))):
        if own and own != key:
            return key, set(), f"the branch {branch} names {key}, but this is the work of {own}"
    try:
        return key, may_change(ticket_text(key)), ""
    except TicketGone:
        return key, set(), f"{key} does not exist, or the token can't see it"
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        ServiceError,
        NotFound,
        subprocess.SubprocessError,
        SystemExit,
    ) as e:
        return key, set(), f"{type(e).__name__}: {e}"


def guarded_gate(repo: str, base: str) -> Iterator[Failure]:
    touched = guarded_changes(repo, base) if is_kit(repo) else {}
    if not touched:
        return
    key, allowed, unread = _asked_for(repo)
    for name, paths in touched.items():
        if name in allowed:
            continue
        why = (
            f"the ticket can't be read ({unread}), so nothing shows that a person asked. It needs"
            if unread
            else f"only a person adds it, and {key} lacks"
        )
        yield Failure("guarded files", f"{', '.join(paths)}: {why} the line `May change: {name}`")


def image_gate(repo: str, base: str) -> tuple[list[Failure], str]:
    """Check the text in every image that a commit of the branch adds or changes, also one that a later commit takes
    out, since a pull request can link it. Without tesseract nothing fails: the second value suggests it."""
    log = git(
        repo,
        "-c",
        "core.quotePath=false",
        "log",
        "--raw",
        "--no-renames",
        "--no-abbrev",
        "--format=",
        "--diff-filter=AMT",
        f"{base}..HEAD",
    )
    found = {}
    for line in log.splitlines():
        about, _, path = line.partition("\t")
        if about.startswith(":") and path.lower().endswith(IMAGES):
            found[about.split()[3]] = path
    if not found:
        return [], ""
    if not shutil.which("tesseract"):
        return [], f"not checked, install tesseract to check the text in them: {', '.join(sorted(found.values()))}"
    failures = []
    with tempfile.TemporaryDirectory() as tmp:
        for blob, path in found.items():
            copy = Path(tmp) / f"{blob}{PurePosixPath(path).suffix}"
            data = subprocess.run(["git", "-C", repo, "cat-file", "blob", blob], check=True, capture_output=True)
            copy.write_bytes(data.stdout)
            ran = subprocess.run(["bash", str(IMAGE_CHECK), str(copy)], capture_output=True, text=True)
            said = ran.stdout.split("\n")
            if ran.returncode or any(line and line != "CLEAR" for line in said):
                failures.append(Failure("images", f"{path}: {'; '.join(filter(None, said)) or 'the check failed'}"))
    return failures, ""


def kit_sections() -> list[str]:
    template = re.search(r"```markdown\n(.*?)\n```", PR_SKILL.read_text(), re.S)
    return re.findall(r"^## (.+)$", template[1], re.M) if template else []


def section_gate(text: str, sections: Iterable[str]) -> Iterator[Failure]:
    present = {h.strip().lower() for h in re.findall(r"^#+ (.+)$", text, re.M)}
    for s in sections:
        if s.lower() not in present:
            yield Failure("mr sections", f"missing: {s}")


def replay_gate(repo: str, base: str, text: str) -> Iterator[Failure]:
    if not is_kit(repo):
        return
    paths = git(repo, "diff", "--name-only", "--no-renames", "-z", f"{base}...HEAD").split("\0")
    touched = [path for path in paths if any(fnmatch(path, p) for p in REPLAYED)]
    section = SCORES.search(FENCED.sub("", text.replace("\r\n", "\n")))
    if not touched or section and (BOTH_SCORES.search(section[1]) or NOT_RUN.search(section[1])):
        return
    yield Failure(
        "replay scores",
        f"{', '.join(touched)}: under `## Replay scores`, paste what `python3 -B -m factory.replay compare --base "
        f"{base} --yes evals/cases/*.toml` prints, or say `Not run: <reason>`",
    )


def command_gate(repo: str, commands: Iterable[str]) -> Iterator[Failure]:
    for command in commands:
        run = subprocess.run(command, shell=True, cwd=repo, capture_output=True, text=True, errors="replace")
        if run.returncode:
            tail = "\n    ".join((run.stdout + run.stderr).strip().splitlines()[-15:])
            yield Failure("repo commands", f"{command} exited {run.returncode}\n    {tail}")


def check(repo: str, base: str, protected: Iterable[str] = (), branch_only: Iterable[str] = ()) -> list[Failure]:
    diff = comments.read_diff(repo, base)
    changes = changed(repo, base)
    vendored = comments.unchanged(repo)
    return [
        *file_gates(changes, [*PROTECTED, *protected]),
        *todo_gates(repo, changes, branch_only),
        *line_gates(diff, vendored),
        *comment_gates(diff, comments.origin_name(repo), vendored),
        *churn_gate(repo, base),
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check a diff against the mechanical gates.")
    parser.add_argument("--repo", default=".")
    parser.add_argument("--base", default="origin/main", help="diff against <base>...HEAD")
    parser.add_argument("--config", type=Path, default=Path("factory.toml"), help="for [code] branch_only")
    parser.add_argument("--mr", type=Path, help="file holding the MR description")
    parser.add_argument(
        "--section",
        action="append",
        default=[],
        help="one more required MR section; with none listed in the profile, these replace the pr template's",
    )
    parser.add_argument("--run", action="append", default=[], help="a repo command that must pass; repeat for more")
    parser.add_argument("--allow", action="append", default=[], metavar="GATE=REASON")
    args = parser.parse_args(argv)

    allowed = {}
    for item in args.allow:
        gate, sep, reason = item.partition("=")
        if not sep or not reason.strip() or gate in ALWAYS:
            parser.error(f"--allow {item!r}: needs <gate>=<reason>, and never {' or '.join(ALWAYS)}")
        allowed[gate] = reason
    listed = services.branch_only(load_config(args.config)) if args.config.is_file() else []
    protected, rules = profile_rules(args.repo, args.base, listed)
    failures = check(args.repo, args.base, protected, listed)
    failures += guarded_gate(args.repo, args.base)
    marked, unchecked = image_gate(args.repo, args.base)
    failures += marked
    if args.mr:
        text = args.mr.read_text()
        failures += section_gate(text, required_sections(args.repo, args.base, listed, args.section))
        failures += replay_gate(args.repo, args.base, text)
        branch_profile = profiles.read(args.repo, "HEAD", listed)
        failures += [Failure("mr sections", said) for said in section_list_problems(branch_profile)]
        failures += [
            Failure("profile rules", f"the MR doesn't say that protected path `{path}` is {said}")
            for path, said in rules
            if f"`{path}`" not in text
        ]
    failures += command_gate(args.repo, args.run)
    blocking = [f for f in failures if f.gate not in allowed]

    print(f"gates: {'fail' if blocking else 'pass'}")
    for path, said in rules:
        print(f"the profile's protected path `{path}` is {said}: say so in the MR")
    if unchecked:
        print(f"images {unchecked}")
    for f in blocking:
        print(f"{f.gate}: {f.detail}")
    for gate, reason in allowed.items():
        hits = sum(1 for f in failures if f.gate == gate)
        print(f"allowed {gate} ({hits} hit(s)): {reason}")
    return 1 if blocking else 0


if __name__ == "__main__":
    sys.exit(main())
