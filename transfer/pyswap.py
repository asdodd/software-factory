#!/usr/bin/env python3
"""Turn files into fully commented-out .py files for upload, and back again.

    python3 transfer/pyswap.py to-py [ROOT] [--dry-run]
    python3 transfer/pyswap.py back  [ROOT] [--dry-run]

to-py:  name.md   -> name.md.py     (every line commented out)
        Makefile  -> Makefile.py
back:   name.md.py -> name.md       (only files this script wrote)

Each converted file starts with a header line that records the original name
and whether the file ended with a newline. Every original line follows,
prefixed with "# " (an empty line becomes "#"). The result is a valid Python
file that does nothing, and "back" restores the original bytes exactly.

Skipped: files that already end in .py, files that aren't UTF-8 text (binary
files), symlinks, the .git directory, and this script. "back" only touches .py files
that start with this script's header, so real Python files are never
changed. Nothing is written if any target name already exists.
"""

import argparse
import os
import sys
from pathlib import Path

HEADER = "# pyswap: "
SKIP_DIRS = {".git"}


def encode(name, text):
    lines = text.split("\n")
    final_newline = text.endswith("\n")
    if final_newline:
        lines = lines[:-1]
    header = f"{HEADER}original={name} final-newline={'yes' if final_newline else 'no'}"
    body = ["# " + line if line else "#" for line in lines]
    return "\n".join([header] + body) + "\n"


def decode(text):
    lines = text.split("\n")
    header, body = lines[0], lines[1:]
    if body and body[-1] == "":
        body = body[:-1]
    fields = dict(part.split("=", 1) for part in header[len(HEADER) :].split(" ") if "=" in part)
    out = []
    for line in body:
        if line == "#":
            out.append("")
        elif line.startswith("# "):
            out.append(line[2:])
        else:
            raise ValueError(f"line not written by pyswap: {line[:40]!r}")
    result = "\n".join(out)
    if fields.get("final-newline") == "yes":
        result += "\n"
    return fields["original"], result


def read_text(path):
    try:
        data = path.read_bytes()
        if b"\0" in data:
            return None
        return data.decode("utf-8")
    except (UnicodeDecodeError, OSError):
        return None


def walk(root):
    """Regular files under root, never following or returning symlinks."""
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for name in sorted(filenames):
            path = Path(dirpath) / name
            if path.is_file() and not path.is_symlink():
                yield path


def files(root):
    me = Path(__file__).resolve()
    for path in walk(root):
        if path.resolve() != me:
            yield path


def plan(root, direction):
    jobs, skipped = [], []
    for path in files(root):
        if direction == "to-py":
            if path.suffix == ".py":
                continue
            text = read_text(path)
            if text is None:
                skipped.append(path)
                continue
            jobs.append((path, path.with_name(path.name + ".py"), encode(path.name, text)))
        else:
            if path.suffix != ".py":
                continue
            text = read_text(path)
            if text is None or not text.startswith(HEADER):
                continue
            name, original = decode(text)
            jobs.append((path, path.with_name(name), original))
    return jobs, skipped


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("direction", choices=["to-py", "back"])
    parser.add_argument("root", nargs="?", default=".")
    parser.add_argument("--dry-run", action="store_true", help="list the conversions without making them")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    if not root.is_dir():
        sys.exit(f"not a directory: {root}")
    try:
        jobs, skipped = plan(root, args.direction)
    except (ValueError, KeyError) as err:
        sys.exit(f"cannot convert back: {err}; nothing written")

    targets = [dst for _, dst, _ in jobs]
    clashes = [dst for dst in targets if dst.exists()]
    dupes = {dst for dst in targets if targets.count(dst) > 1}
    if clashes or dupes:
        for dst in sorted(set(clashes) | dupes):
            print(f"target already exists: {dst.relative_to(root)}", file=sys.stderr)
        sys.exit("nothing written")

    for path in skipped:
        print(f"skipped (not UTF-8 text): {path.relative_to(root)}", file=sys.stderr)
    for src, dst, content in jobs:
        print(f"{src.relative_to(root)} -> {dst.name}")
        if not args.dry_run:
            dst.write_bytes(content.encode("utf-8"))
            src.unlink()
    verb = "would convert" if args.dry_run else "converted"
    print(f"{verb} {len(jobs)} file(s)")


if __name__ == "__main__":
    main()
