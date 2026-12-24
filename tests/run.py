"""Run the tests several at a time, and print only what failed.

    python3 -B tests/run.py                  # all of them, in about a minute
    python3 -B tests/run.py test_board       # one file, or several

Each file runs in a process of its own. The simulator's tests mostly wait, so each
of those does too.
"""

import re
import subprocess
import sys
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).parent
AT_ONCE = 6
SPLIT = "test_board_sim"
RAN = re.compile(r"^Ran (\d+) tests?", re.MULTILINE)


def parts(name: str) -> list[str]:
    if name != SPLIT:
        return [f"tests.{name}"]
    sys.path.insert(0, str(HERE.parent))
    cases = unittest.defaultTestLoader.loadTestsFromName(f"tests.{name}")
    return [test.id() for case in cases for test in case]


def run(part: str) -> tuple[str, bool, int, str]:
    done = subprocess.run(
        [sys.executable, "-B", "-m", "unittest", "-b", part],
        cwd=HERE.parent,
        text=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    ran = RAN.search(done.stdout)
    return part, done.returncode == 0, int(ran.group(1)) if ran else 0, done.stdout


def main(asked: list[str]) -> int:
    started = time.time()
    names = sorted(path.stem for path in HERE.glob("test_*.py"))
    unknown = set(asked) - set(names)
    if unknown:
        raise SystemExit(f"There is no {', '.join(sorted(unknown))}. There are: {', '.join(names)}")
    todo = [part for name in sorted(asked or names, key=lambda n: n != SPLIT) for part in parts(name)]
    total, failed = 0, 0
    with ThreadPoolExecutor(AT_ONCE) as pool:
        for part, passed, ran, said in pool.map(run, todo):
            total += ran
            if not passed:
                failed += 1
                print(f"FAILED  {part}\n{said}")
    print(
        f"Ran {total} tests in {time.time() - started:.0f}s: "
        + (f"{failed} of {len(todo)} parts failed" if failed else "all passed")
    )
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
