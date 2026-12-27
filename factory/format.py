"""Format this kit's Python with Black, changing only the lines a branch changed.

The kit was not written with Black, so formatting whole files would bury a
change. A formatting change that is big anyway is written only with --big,
which a person has to agree to. Before asking, it leaves as it was any statement,
such as a long table, whose rewrite is over SPREAD times the lines changed in it.
"""

import argparse
import difflib
import os
import re
import subprocess
import sys
import venv
from collections.abc import Iterator
from pathlib import Path

VERSION = "26.12.0"
WIDTH = 120
BIG = 200
SPREAD = 10
STYLE = ("-q", "-l", str(WIDTH), "-t", "py311", "--preview", "--enable-unstable-feature", "string_processing")
SKIP = "hooks/"
HUNK = re.compile(r"^@@ -\S+ \+(\d+)(?:,(\d+))? @@", re.MULTILINE)


def black() -> list[str]:
    """The command for the Black this kit uses, installed on first use in the person's cache folder."""
    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    home = cache / "software-factory" / f"black-{VERSION}"
    program = home / "bin" / "black"
    if not program.exists():
        venv.create(home, with_pip=True, clear=True)
        run = subprocess.run(
            [str(home / "bin" / "python"), "-m", "pip", "install", "-q", f"black=={VERSION}"],
            capture_output=True,
            text=True,
        )
        if run.returncode:
            raise SystemExit(f"Black could not be installed: {run.stderr.strip()[-300:]}")
    return [str(program)]


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout


def changed(repo: Path, base: str) -> Iterator[tuple[str, list[tuple[int, int]]]]:
    """Each Python file the branch changed, committed or not, with its changed lines. No lines means all of them."""
    since = _git(repo, "merge-base", base, "HEAD").strip()
    for path in _git(repo, "diff", "--name-only", "--diff-filter=d", since, "--", "*.py").splitlines():
        hunks = HUNK.findall(_git(repo, "diff", "-U0", since, "--", path))
        lines = [(int(start), int(start) + int(count or 1) - 1) for start, count in hunks if count != "0"]
        if lines:
            yield path, lines
    for path in _git(repo, "ls-files", "--others", "--exclude-standard", "--", "*.py").splitlines():
        yield path, []


def old_lines(repo: Path, base: str, path: str) -> set[str]:
    """The lines the file has where the branch left the base. A new file has none."""
    since = _git(repo, "merge-base", base, "HEAD").strip()
    shown = subprocess.run(["git", "-C", str(repo), "show", f"{since}:{path}"], capture_output=True, text=True)
    return set(shown.stdout.splitlines())


def formatted(command: list[str], text: str, lines: list[tuple[int, int]]) -> str:
    ranges = [f"--line-ranges={first}-{last}" for first, last in lines]
    run = subprocess.run([*command, *STYLE, *ranges, "-"], input=text, capture_output=True, text=True)
    if run.returncode:
        raise SystemExit(f"Black failed: {run.stderr.strip()[-300:]}")
    return run.stdout


def size(before: str, after: str) -> int:
    matcher = difflib.SequenceMatcher(None, before.splitlines(), after.splitlines(), autojunk=False)
    return sum(i2 - i1 + j2 - j1 for tag, i1, i2, j1, j2 in matcher.get_opcodes() if tag != "equal")


def rewrites(command: list[str], text: str, lines: list[tuple[int, int]]) -> dict[tuple[int, int], int]:
    """The changed ranges that would each rewrite far more than the branch changed there, and how many lines."""
    found = {}
    for first, last in lines:
        cost = size(text, formatted(command, text, [(first, last)]))
        if cost > SPREAD * (last - first + 1):
            found[first, last] = cost
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Format the Python lines this branch changed, with Black.")
    parser.add_argument("--repo", type=Path, default=Path("."))
    parser.add_argument("--base", default="origin/main")
    parser.add_argument("--all", action="store_true", help="format every file of the kit, whoever changed it")
    parser.add_argument(
        "--big", action="store_true", help=f"write it even if it changes more than {BIG} lines; ask the person first"
    )
    args = parser.parse_args(argv)
    todo = changed(args.repo, args.base)
    if args.all:
        todo = ((path, []) for path in _git(args.repo, "ls-files", "--", "*.py").splitlines())
    command = black()
    files = [(path, lines, (args.repo / path).read_text()) for path, lines in todo if not path.startswith(SKIP)]
    new = {path: formatted(command, before, lines) for path, lines, before in files}
    if not args.big and sum(size(before, new[path]) for path, _, before in files) > BIG:
        for path, lines, before in files:
            left = rewrites(command, before, lines)
            kept = [span for span in lines if span not in left]
            if left:
                new[path] = formatted(command, before, kept) if kept else before
            for (first, _), cost in left.items():
                print(f"left {path}:{first} as it was: formatting the statement there would change {cost} lines")
    total = sum(size(before, new[path]) for path, _, before in files)
    if total > BIG and not args.big:
        print(
            f"Nothing was written: this would change {total} lines in {len(new)} files. "
            "Ask the person, and with their yes run it again with --big."
        )
        return 1
    for path, text in new.items():
        if (args.repo / path).read_text() != text:
            (args.repo / path).write_text(text)
            print(f"formatted {path}")
    long = []
    for path, text in new.items():
        old = old_lines(args.repo, args.base, path)
        numbered = enumerate(text.splitlines(), 1)
        long += [f"{path}:{n}" for n, line in numbered if len(line) > WIDTH and line not in old]
    if long:
        print(f"Black can't break these lines, so wrap them to {WIDTH} characters by hand: {', '.join(long)}")
        return 1
    print(f"{len(new)} files are formatted.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
