"""Score how ready a repo is for an agent, from its file names alone.

    python3 -B -m factory.repo_score repos/portal

No file is opened, so this can run before the proprietary check.
"""

import argparse
import re
import subprocess
import sys
from dataclasses import dataclass


@dataclass(frozen=True)
class Criterion:
    name: str
    points: int
    pattern: str
    fix: str


CRITERIA = (
    Criterion(
        "tests",
        25,
        r"(^|/)tests?/.+|(^|/)test_[^/]+\.py$|_test\.(cc|cpp|go|py)$|\.(test|spec)\.[jt]sx?$",
        "add a test suite; without one the agent can't prove a change",
    ),
    Criterion("CI", 15, r"^\.gitlab-ci\.yml$|^\.github/workflows/.+|^Jenkinsfile$", "run the tests on every MR"),
    Criterion(
        "build file",
        10,
        r"(^|/)(pyproject\.toml|setup\.(py|cfg)|CMakeLists\.txt|Makefile|meson\.build|BUILD"
        r"(\.bazel)?|package\.json|Cargo\.toml|go\.mod|pom\.xml)$",
        "add a build file with one entry point",
    ),
    Criterion(
        "lint config",
        10,
        r"(^|/)(\.?ruff\.toml|\.flake8|\.clang-(tidy|format)|\.pre-commit-config\.yaml|"
        r"eslint\.config\..+|\.eslintrc.*|pyproject\.toml)$",
        "add a linter, so style is checked and not argued",
    ),
    Criterion("agent instructions", 10, r"^(AGENTS|CLAUDE)\.md$", "write down the commands and rules"),
    Criterion(
        "pinned dependencies",
        10,
        r"(^|/)(uv\.lock|poetry\.lock|requirements[^/]*\.txt|package-lock\.json|"
        r"yarn\.lock|pnpm-lock\.yaml|Cargo\.lock|go\.sum|conan\.lock|vcpkg\.json)$",
        "pin versions",
    ),
    Criterion("dev container", 5, r"(^|/)(Dockerfile[^/]*|Containerfile)$|^\.devcontainer/", "add a Dockerfile"),
    Criterion("readme", 5, r"^README(\.\w+)?$", "say what the repo is and how to run it"),
    Criterion("code owners", 5, r"(^|/)CODEOWNERS$", "name who approves what"),
    Criterion(
        "MR template",
        5,
        r"^\.gitlab/merge_request_templates/|^\.github/pull_request_template\.md$",
        "add the team's MR format",
    ),
)
LEVELS = ((90, 5), (75, 4), (55, 3), (35, 2), (0, 1))


def score(files: list[str]) -> tuple[int, list[Criterion]]:
    """(percent, the criteria the repo misses)."""
    missing = [c for c in CRITERIA if not any(re.search(c.pattern, f, re.IGNORECASE) for f in files)]
    total = sum(c.points for c in CRITERIA)
    return round(100 * (total - sum(c.points for c in missing)) / total), missing


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Score how ready a repo is for an agent.")
    parser.add_argument("repo")
    args = parser.parse_args(argv)
    files = subprocess.run(
        ["git", "-C", args.repo, "ls-files"], check=True, capture_output=True, text=True
    ).stdout.splitlines()
    percent, missing = score(files)
    level = next(level for floor, level in LEVELS if percent >= floor)
    print(f"readiness: {percent}% (level {level} of 5)")
    for c in missing:
        print(f"- missing {c.name} ({c.points} points): {c.fix}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
