"""To-do files: .software-factory/TODO/, one for each ticket that left something for later.

    python3 -B -m factory.todo add <clone> --file <json|->
    python3 -B -m factory.todo check <file>...

`add` reads {"key", "title", "ticket", "repos": {name: url}, "todos": [{"heading", "what", "why",
"why_not", "where", "done_when", "kind"}]}, where key and ticket are null for a subject no ticket made.
"""

import argparse
import datetime
import json
import re
import sys
import unicodedata
import urllib.parse
from pathlib import Path

from factory import services
from factory.config import load_config
from factory.mirror import git

FOLDER = ".software-factory/TODO"
KINDS = ("bug", "check", "debt", "idea")
TITLE_CHARS = 40
FIELDS = {
    "what": "What to do",
    "why": "Why it matters",
    "why_not": "Why not in the ticket",
    "where": "Where",
    "done_when": "Done when",
    "kind": "Kind",
}
KEY = re.compile(r"[A-Za-z][A-Za-z0-9.-]*-\d+")
NAME = re.compile(rf"(?:{KEY.pattern}_)?[a-z0-9]+(?:-[a-z0-9]+)*_TODO\.md")
LINK = r"\[[^\]\n]+\]\(https?://[^\s)]+\)"
HEADER = re.compile(
    rf"# To-dos: \S.*\n\n- Ticket: (?:none|{LINK})\n- Repos: {LINK}(?:, {LINK})*\n"
    rf"- MR: (?:{LINK}|branch `[^`\s]+`)\n- Written: \d{{4}}-\d\d-\d\d\n\n"
)
LABEL = re.compile(r"^\*\*([^*\n]+):\*\*(.*)$", re.M)


def file_name(key: str | None, title: str) -> str:
    """Safe on every file system: ASCII, lower case, [a-z0-9-], and a short title."""
    plain = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode().lower()
    slug = "-".join(re.findall(r"[a-z0-9]+", plain))
    if len(slug) > TITLE_CHARS:
        cut = slug[: TITLE_CHARS + 1]
        slug = cut.rsplit("-", 1)[0] if "-" in cut else cut[:TITLE_CHARS]
    return f"{key + '_' if key else ''}{slug or 'todo'}_TODO.md"


def problems(name: str, text: str) -> list[str]:
    """Empty when the name and the format are right."""
    found = []
    if not NAME.fullmatch(name):
        found.append("its name is not <KEY>_<short-title>_TODO.md")
    header = HEADER.match(text)
    if not header:
        return [*found, "the top is not the title, then the Ticket, Repos, MR and Written lines"]
    before, *sections = re.split(r"^## ", text[header.end() :], flags=re.M)
    if before.strip() or not sections:
        found.append("it needs a `## <heading>` section for each to-do, and nothing before the first")
    for section in sections:
        heading, _, body = section.partition("\n")
        intro, *parts = LABEL.split(body)
        labels, values = parts[::3], [(a + b).strip() for a, b in zip(parts[1::3], parts[2::3], strict=True)]
        if intro.strip() or labels != list(FIELDS.values()) or not all(values):
            found.append(f"{heading}: needs, in order and filled in: {', '.join(FIELDS.values())}")
        elif values[-1] not in KINDS:
            found.append(f"{heading}: Kind is one of {', '.join(KINDS)}")
    return found


def _web(cfg: dict) -> tuple[str, str]:
    """The code tool's kind, and the address of its pages."""
    settings = cfg.get("code", {})
    kind = settings.get("kind", "")
    url = settings.get("url", "https://github.com" if kind == "github" else "").rstrip("/")
    if kind == "github":
        url = url.removesuffix("/api/v3").replace("://api.", "://")
    return kind, url


def mr_line(cfg: dict, repo: str, branch: str) -> str:
    """A search that finds the branch's MR, open or merged, or the branch's name where the tool has no such link."""
    kind, url = _web(cfg)
    path = services.projects(cfg).get(repo)
    wanted = urllib.parse.quote(branch, safe="")
    if path and url and kind == "github":
        return f"[{branch}]({url}/{path}/pulls?q=is%3Apr+head%3A{wanted})"
    if path and url and kind == "gitlab":
        return f"[{branch}]({url}/{path}/-/merge_requests?scope=all&state=all&source_branch={wanted})"
    return f"branch `{branch}`"


def _section(item: dict) -> str:
    fields = "".join(f"\n**{label}:** {str(item.get(name) or '').strip()}\n" for name, label in FIELDS.items())
    return f"## {' '.join(str(item.get('heading') or '').split())}\n{fields}"


def add(clone: Path, note: dict, cfg: dict) -> Path:
    """Write the ticket's file, or add sections to the one it has."""
    if clone.resolve().name in services.branch_only(cfg):
        raise SystemExit(
            f"{clone.resolve().name} is in [code] branch_only: give this kit's clone, and name the repo under repos"
        )
    key, title = note.get("key"), " ".join(str(note.get("title") or "").split())
    if key is not None and not KEY.fullmatch(str(key)):
        raise SystemExit(f"key should be a ticket's key or null, not {key!r}")
    sections = [_section(item) for item in note.get("todos") or []]
    folder = clone / FOLDER
    path = folder / file_name(key, title)
    if key:
        path = next(iter(sorted(folder.glob(f"{key}_*_TODO.md"))), path)
    if path.is_file():
        text = path.read_text().rstrip("\n") + "\n"
        headings = set(re.findall(r"^## .+$", text, re.M))
        repeated = [s.partition("\n")[0] for s in sections if s.partition("\n")[0] in headings]
        if repeated:
            raise SystemExit(f"{path.name} already has: {', '.join(repeated)}")
    else:
        branch = git("-C", clone, "branch", "--show-current").stdout.strip()
        if not branch:
            raise SystemExit(f"{clone} is on no branch")
        ticket = note.get("ticket")
        repos = ", ".join(f"[{name}]({url})" for name, url in (note.get("repos") or {}).items())
        text = (
            f"# To-dos: {title}\n\n"
            f"- Ticket: {f'[{key}: {title}]({ticket})' if key and ticket else 'none'}\n"
            f"- Repos: {repos}\n"
            f"- MR: {mr_line(cfg, clone.resolve().name, branch)}\n"
            f"- Written: {datetime.date.today().isoformat()}\n"
        )
    text = "\n".join([text, *sections])
    wrong = problems(path.name, text)
    if wrong or not sections:
        raise SystemExit("nothing written: " + "; ".join(wrong or ["no todos"]))
    folder.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Write and check to-do files.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("add", help="write a ticket's to-do file, or add to it")
    p.add_argument("clone", type=Path)
    p.add_argument("--file", required=True, help="the JSON; - reads it from standard input")
    p.add_argument("--config", default="factory.toml")
    sub.add_parser("check", help="say what is wrong with to-do files").add_argument("files", type=Path, nargs="+")
    args = parser.parse_args(argv)
    if args.cmd == "add":
        text = sys.stdin.read() if args.file == "-" else Path(args.file).read_text()
        print(add(args.clone, json.loads(text), load_config(args.config)))
        return 0
    wrong = [f"{path}: {said}" for path in args.files for said in problems(path.name, path.read_text())]
    print("\n".join(wrong) or "ok")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
