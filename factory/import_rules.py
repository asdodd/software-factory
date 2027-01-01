"""Check a repo's Python imports and C++ includes against its own allow and deny rules.

    python3 -B factory/import_rules.py <clone> --base origin/main   # what this change adds
    python3 -B factory/import_rules.py <clone> --all                # everything there now
    python3 -B factory/import_rules.py <clone> --graph              # who imports whom, to write rules from

The rules are in the repo's .software-factory/imports.toml, or in the file --rules names. The `import-rules` skill
has the format. It needs only Python and git, so a repo's CI can run a copy of this file. With --base, what the
base already breaks is let through, and the base's own rules apply too, so a change can't loosen its own check.
"""

import argparse
import ast
import fnmatch
import functools
import posixpath
import re
import subprocess
import sys
import tomllib
import warnings
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

RULES = ".software-factory/imports.toml"
PYTHON = (".py", ".pyi")
CPP = (".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp", ".hxx", ".inl", ".ipp", ".cu", ".cuh")
PYTHON_ROOTS = (".", "src")
CPP_ROOTS = (".", "include", "src")
COMMENT_OR_STRING = re.compile(r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\\n])*"', re.S)
INCLUDE = re.compile(r'^[ \t]*#[ \t]*include[ \t]*([<"])([^">\n]+)[">]', re.M)
KEYS = {"": {"roots", "exclude", "rule", "independent"}}
KEYS |= {"rule": {"from", "deny", "allow", "only", "why"}, "independent": {"between", "allow", "why"}}


class BadRules(Exception):
    pass


@dataclass(frozen=True)
class Rule:
    source: str
    deny: tuple[str, ...]
    allow: tuple[str, ...]
    only: tuple[str, ...] | None
    why: str


@dataclass(frozen=True)
class Independent:
    between: str
    allow: tuple[str, ...]
    why: str


@dataclass(frozen=True)
class Rules:
    roots: tuple[str, ...]
    exclude: tuple[str, ...]
    rules: tuple[Rule, ...]
    independent: tuple[Independent, ...]


@dataclass(frozen=True)
class Import:
    """`target` is a path in the repo when `local`, else the name as written: numpy.linalg, boost/asio.hpp."""

    source: str
    line: int
    target: str
    local: bool


@dataclass(frozen=True)
class Violation:
    imported: Import
    broke: str
    why: str

    def __str__(self) -> str:
        at = self.imported
        return f"{at.source}:{at.line}: imports {at.target}, which {self.broke}. {self.why}"


@functools.cache
def _regex(pattern: str) -> re.Pattern[str]:
    parts = re.split(r"(\*\*|\*|\?)", pattern.rstrip("/"))
    wild = {"**": ".*", "*": "[^/]*", "?": "[^/]"}
    return re.compile("".join(wild.get(part, re.escape(part)) for part in parts))


def matched(pattern: str, name: str, local: bool = True) -> str | None:
    """The part of `name` that the pattern covers: all of it, or a folder or module above it."""
    ends = [m.start() for m in re.finditer("/" if local else r"[/.]", name)]
    return next((name[:end] for end in [*ends, len(name)] if _regex(pattern).fullmatch(name[:end])), None)


def _any(patterns: Iterable[str], imported: Import) -> str | None:
    return next((p for p in patterns if matched(p, imported.target, imported.local) is not None), None)


def _strings(table: dict, key: str, where: str) -> tuple[str, ...]:
    value = table.get(key, [])
    if not isinstance(value, list) or not all(isinstance(one, str) and one for one in value):
        raise BadRules(f"{where}: `{key}` must be a list of strings")
    return tuple(value)


def _string(table: dict, key: str, where: str) -> str:
    value = table.get(key)
    if not isinstance(value, str) or not value.strip():
        raise BadRules(f"{where}: `{key}` is missing")
    return value.strip()


def _known(table: object, kind: str, where: str) -> dict:
    if not isinstance(table, dict):
        raise BadRules(f"{where} must be a table")
    if unknown := sorted(set(table) - KEYS[kind]):
        raise BadRules(f"{where}: unknown key `{unknown[0]}`")
    return table


def parse(text: str, where: str = RULES) -> Rules:
    try:
        data = _known(tomllib.loads(text), "", where)
    except tomllib.TOMLDecodeError as e:
        raise BadRules(f"{where}: {e}") from None
    rules, independent = [], []
    for number, table in enumerate(data.get("rule", []), 1):
        at = f"{where}: rule {number}"
        _known(table, "rule", at)
        if "deny" not in table and "only" not in table:
            raise BadRules(f"{at} needs `deny` or `only`")
        rules.append(
            Rule(
                _string(table, "from", at),
                _strings(table, "deny", at),
                _strings(table, "allow", at),
                _strings(table, "only", at) if "only" in table else None,
                _string(table, "why", at),
            )
        )
    for number, table in enumerate(data.get("independent", []), 1):
        at = f"{where}: independent {number}"
        _known(table, "independent", at)
        independent.append(
            Independent(_string(table, "between", at), _strings(table, "allow", at), _string(table, "why", at))
        )
    return Rules(_strings(data, "roots", where), _strings(data, "exclude", where), tuple(rules), tuple(independent))


def judge(imported: Import, rules: Rules) -> Iterator[Violation]:
    for rule in rules.rules:
        if matched(rule.source, imported.source) is None or _any(rule.allow, imported):
            continue
        if denied := _any(rule.deny, imported):
            yield Violation(imported, f"`{rule.source}` must not import (`{denied}`)", rule.why)
        elif rule.only is not None and imported.local:
            if not _any((rule.source, *rule.only), imported):
                yield Violation(imported, f"is not in what `{rule.source}` may import", rule.why)
    for apart in rules.independent:
        mine = matched(apart.between, imported.source)
        theirs = matched(apart.between, imported.target) if imported.local else None
        if mine and theirs and mine != theirs and not _any(apart.allow, imported):
            yield Violation(imported, f"is another of `{apart.between}` than {mine}", apart.why)


def _roots(given: Sequence[str], usual: Sequence[str], files: Iterable[str]) -> list[str]:
    folders = {"."}
    for path in files:
        parts = path.split("/")[:-1]
        folders.update("/".join(parts[: n + 1]) for n in range(len(parts)))
    found = []
    for pattern in given or usual:
        found += sorted(f for f in folders if fnmatch.fnmatchcase(f, pattern.rstrip("/")))
    return found


def _under(root: str, path: str) -> str | None:
    if root == ".":
        return path
    return path[len(root) + 1 :] if path.startswith(f"{root}/") else None


def _modules(files: Iterable[str], roots: Sequence[str]) -> dict[str, str]:
    """Each dotted name that a Python import can reach in the repo, and its file or folder."""
    modules: dict[str, str] = {}
    for root in roots:
        for path in files:
            inside = _under(root, path)
            if inside is None or not path.endswith(PYTHON):
                continue
            parts = inside.rsplit(".", 1)[0].split("/")
            if parts[-1] == "__init__":
                parts.pop()
            if parts:
                modules.setdefault(".".join(parts), path)
            for n in range(1, len(parts)):
                folder = "/".join(parts[:n])
                modules.setdefault(".".join(parts[:n]), folder if root == "." else f"{root}/{folder}")
    return modules


def _python_names(source: str, text: str) -> Iterator[tuple[int, str, str]]:
    """Each import as (line, module, name taken from it or ""). A relative one starts with its folder's path."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", SyntaxWarning)
        tree = ast.parse(text, source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield node.lineno, alias.name, ""
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if node.level:
                folder = source.split("/")[: -node.level]
                module = "/".join(folder) + (f":{module}" if module else ":")
            for alias in node.names:
                yield node.lineno, module, "" if alias.name == "*" else alias.name


def _python(source: str, text: str, modules: dict[str, str], files: set[str]) -> Iterator[Import]:
    for line, module, name in _python_names(source, text):
        if ":" in module:
            folder, _, rest = module.partition(":")
            base = posixpath.join(folder, *rest.split(".")) if rest else folder
            tries = [posixpath.join(base, name), base] if name else [base]
            ends = (".py", ".pyi", "/__init__.py")
            found = next((t + e for t in tries for e in ends if t + e in files), base or ".")
            yield Import(source, line, found, True)
            continue
        dotted = f"{module}.{name}" if name else module
        parts = dotted.split(".")
        known = next((".".join(parts[:n]) for n in range(len(parts), 0, -1) if ".".join(parts[:n]) in modules), None)
        if known is None:
            yield Import(source, line, dotted, False)
        else:
            yield Import(source, line, modules[known], True)


def _cpp(source: str, text: str, roots: Sequence[str], files: set[str]) -> Iterator[Import]:
    def blank(found: re.Match[str]) -> str:
        return found[0] if found[0].startswith('"') else re.sub(r"[^\n]", " ", found[0])

    text = COMMENT_OR_STRING.sub(blank, text)
    for found in INCLUDE.finditer(text):
        quote, name = found[1], found[2].strip()
        folders = ([posixpath.dirname(source) or "."] if quote == '"' else []) + list(roots)
        tries = (posixpath.normpath(posixpath.join(folder, name)) for folder in folders)
        path = next((t for t in tries if t in files), None)
        yield Import(source, text.count("\n", 0, found.start()) + 1, path or name, path is not None)


def imports(
    files: Iterable[str], read: Callable[[list[str]], dict[str, str]], rules: Rules
) -> tuple[list[Import], list[str]]:
    """Every import of the repo's Python and C++, and the files that couldn't be parsed."""
    everything = set(files)
    code = sorted(
        path
        for path in everything
        if path.endswith(PYTHON + CPP) and not any(matched(p, path) is not None for p in rules.exclude)
    )
    modules = _modules(sorted(everything), _roots(rules.roots, PYTHON_ROOTS, everything))
    includes = _roots(rules.roots, CPP_ROOTS, everything)
    found: list[Import] = []
    unread: list[str] = []
    for path, text in read(code).items():
        if path.endswith(CPP):
            found += _cpp(path, text, includes, everything)
            continue
        try:
            found += _python(path, text, modules, everything)
        except (SyntaxError, ValueError):
            unread.append(path)
    return found, unread


def _git(repo: Path, *args: str, given: bytes | None = None) -> bytes:
    return subprocess.run(["git", "-C", str(repo), *args], input=given, check=True, capture_output=True).stdout


def _names(out: bytes) -> list[str]:
    return [name for name in out.decode(errors="surrogateescape").split("\0") if name]


def here(repo: Path, rules: Rules) -> tuple[list[Import], list[str]]:
    """As the files are on disk now, new ones included."""
    listed = _names(_git(repo, "ls-files", "-z", "-co", "--exclude-standard"))
    files = [name for name in listed if (repo / name).is_file() and not (repo / name).is_symlink()]
    return imports(files, lambda code: {n: (repo / n).read_text(errors="replace") for n in code}, rules)


def at(repo: Path, ref: str, rules: Rules) -> tuple[list[Import], list[str]]:
    """As committed at `ref`."""
    blobs = {}
    for entry in _names(_git(repo, "ls-tree", "-r", "-z", "--full-tree", ref)):
        meta, _, name = entry.partition("\t")
        mode, kind, blob = meta.split()
        if kind == "blob" and mode != "120000":
            blobs[name] = blob

    def read(code: list[str]) -> dict[str, str]:
        out = _git(repo, "cat-file", "--batch", given="".join(f"{blobs[n]}\n" for n in code).encode())
        texts, start = {}, 0
        for name in code:
            end = out.index(b"\n", start)
            size = int(out[start:end].split()[2])
            texts[name] = out[end + 1 : end + 1 + size].decode(errors="replace")
            start = end + size + 2
        return texts

    return imports(blobs, read, rules)


def _renamed(repo: Path, fork: str) -> dict[str, str]:
    """Old path by new path."""
    fields = _names(_git(repo, "diff", "-z", "-M", "--name-status", "--diff-filter=R", fork))
    return {new: old for old, new in zip(fields[1::3], fields[2::3], strict=True)}


def _judged(found: tuple[list[Import], list[str]], rules: Rules) -> tuple[list[Violation], list[str]]:
    return [broken for one in found[0] for broken in judge(one, rules)], found[1]


def check(repo: Path, rule_sets: Sequence[Rules], base: str | None) -> list[str]:
    """What is wrong now and, with `base`, wasn't already so where this branch left it."""
    fork = _git(repo, "merge-base", base, "HEAD").decode().strip() if base else None
    moved = _renamed(repo, fork) if fork else {}
    problems: list[str] = []
    for rules in rule_sets:
        violations, unread = _judged(here(repo, rules), rules)
        old_violations, old_unread = _judged(at(repo, fork, rules), rules) if fork else ([], [])
        had = Counter((v.imported.source, v.imported.target) for v in old_violations)
        for one in sorted(violations, key=lambda v: (v.imported.source, v.imported.line)):
            source, target = one.imported.source, one.imported.target
            key = (moved.get(source, source), moved.get(target, target))
            if had[key]:
                had[key] -= 1
            else:
                problems.append(str(one))
        problems += [
            f"{path}: can't be parsed, so its imports weren't checked"
            for path in unread
            if moved.get(path, path) not in old_unread
        ]
    return list(dict.fromkeys(problems))


def _folder(path: str, depth: int) -> str:
    parts = path.split("/")
    return "/".join(parts[: min(depth, len(parts) - 1)]) or parts[0]


def graph(found: Sequence[Import], depth: int) -> list[str]:
    """How many imports go from each folder to each other one, and the outside names each takes in."""
    inside = Counter((_folder(i.source, depth), _folder(i.target, depth)) for i in found if i.local)
    outside = Counter((_folder(i.source, depth), re.split(r"[./]", i.target)[0]) for i in found if not i.local)
    lines = ["Inside the repo (from -> to: imports):"]
    lines += [f"  {a} -> {b}: {n}" for (a, b), n in sorted(inside.items()) if a != b]
    lines.append("Outside it, or not found under `roots`:")
    for folder in sorted({a for a, _ in outside}):
        lines.append(f"  {folder} -> {', '.join(sorted(b for a, b in outside if a == folder))}")
    return lines


def _stale(repo: Path, rules: Rules) -> Iterator[str]:
    files = _names(_git(repo, "ls-files", "-z", "-co", "--exclude-standard"))
    for pattern in [*(r.source for r in rules.rules), *(i.between for i in rules.independent)]:
        if not any(matched(pattern, path) is not None for path in files):
            yield f"warning: no file matches `{pattern}`"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check a repo's imports against its allow and deny rules.")
    parser.add_argument("repo", type=Path)
    parser.add_argument("--rules", type=Path, help=f"a rules file outside the repo, instead of {RULES}")
    how = parser.add_mutually_exclusive_group(required=True)
    how.add_argument("--base", help="fail only for what the branch adds to this ref")
    how.add_argument("--all", action="store_true", help="every violation there is")
    how.add_argument("--graph", action="store_true", help="show who imports whom; needs no rules")
    parser.add_argument("--depth", type=int, default=2, help="folder levels in --graph")
    args = parser.parse_args(argv)
    try:
        repo = Path(_git(args.repo, "rev-parse", "--show-toplevel").decode().strip())
        texts = []
        given = args.rules or repo / RULES
        if given.is_file():
            texts.append(parse(given.read_text(), str(args.rules or RULES)))
        if args.base and not args.rules:
            fork = _git(repo, "merge-base", args.base, "HEAD").decode().strip()
            if _git(repo, "ls-tree", "--name-only", fork, RULES):
                texts.append(parse(_git(repo, "show", f"{fork}:{RULES}").decode(), f"{RULES} on {args.base}"))
        if args.graph:
            print("\n".join(graph(here(repo, texts[0] if texts else Rules((), (), (), ()))[0], args.depth)))
            return 0
        if not texts:
            raise BadRules(f"{given} doesn't exist")
        problems = check(repo, texts, args.base)
        if args.all:
            for warning in _stale(repo, texts[0]):
                print(warning)
    except BadRules as e:
        print(e, file=sys.stderr)
        return 2
    except subprocess.CalledProcessError as e:
        print(e.stderr.decode(errors="replace").strip(), file=sys.stderr)
        return 2
    print("\n".join(problems) if problems else "imports: ok")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
