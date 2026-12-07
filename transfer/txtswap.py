#!/usr/bin/env python3
"""Rename files to .txt for upload, and back again afterwards.

    python3 transfer/txtswap.py to-txt [ROOT] [--dry-run]
    python3 transfer/txtswap.py back   [ROOT] [--dry-run]

to-txt:  name.md         -> name.md.txt
         name (no ext)   -> name.noext.txt
back:    name.md.txt     -> name.md
         name.noext.txt  -> name

Files that already end in .txt (for example LICENSE.txt) are never touched,
so the round trip is exact. Only names change; file contents are not read or
modified. The .git directory, symlinks and this script are skipped. Nothing is renamed
if any target name already exists.
"""

import argparse
import os
import sys
from pathlib import Path

NOEXT = ".noext.txt"
MD_TXT = ".md.txt"
SKIP_DIRS = {".git"}


def to_txt_name(path):
    name = path.name
    if name.endswith(".txt"):
        return None
    if name.endswith(".md"):
        return name + ".txt"
    if path.suffix == "":
        return name + NOEXT
    return None


def back_name(path):
    name = path.name
    if name.endswith(MD_TXT):
        return name[: -len(".txt")]
    if name.endswith(NOEXT):
        return name[: -len(NOEXT)]
    return None


def walk(root):
    """Regular files under root, never following or returning symlinks."""
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for name in sorted(filenames):
            path = Path(dirpath) / name
            if path.is_file() and not path.is_symlink():
                yield path


def plan(root, rename):
    me = Path(__file__).resolve()
    moves = []
    for path in walk(root):
        if path.resolve() == me:
            continue
        new = rename(path)
        if new:
            moves.append((path, path.with_name(new)))
    return moves


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("direction", choices=["to-txt", "back"])
    parser.add_argument("root", nargs="?", default=".")
    parser.add_argument("--dry-run", action="store_true", help="list the renames without making them")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    if not root.is_dir():
        sys.exit(f"not a directory: {root}")
    moves = plan(root, to_txt_name if args.direction == "to-txt" else back_name)

    targets = [dst for _, dst in moves]
    clashes = [dst for dst in targets if dst.exists()]
    dupes = {dst for dst in targets if targets.count(dst) > 1}
    if clashes or dupes:
        for dst in sorted(set(clashes) | dupes):
            print(f"target already exists: {dst.relative_to(root)}", file=sys.stderr)
        sys.exit("nothing renamed")

    for src, dst in moves:
        print(f"{src.relative_to(root)} -> {dst.name}")
        if not args.dry_run:
            src.rename(dst)
    verb = "would rename" if args.dry_run else "renamed"
    print(f"{verb} {len(moves)} file(s)")


if __name__ == "__main__":
    main()
