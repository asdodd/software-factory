"""Run a ticket's builds and tests in a container started from a prebuilt image per repo.

    python3 -B -m factory.sandbox build portal                       refresh the repo's image
    python3 -B -m factory.sandbox create PROJ-123 portal <checkout>  start the ticket's workspace
    python3 -B -m factory.sandbox run PROJ-123 portal -- pytest -q   run a command in it
    python3 -B -m factory.sandbox snapshot PROJ-123 portal before-migration
    python3 -B -m factory.sandbox destroy PROJ-123 portal

`build` starts from the repo's CI image, runs its setup command on a copy of the
repo, and saves the result, so a ticket starts with dependencies installed.
Only the ticket's checkout is mounted, and there is no network unless
[sandbox] names one.
"""

import argparse
import subprocess
import sys
from pathlib import Path

from factory.config import load_config

WORKDIR = "/work"


class Sandbox:
    def __init__(self, cfg: dict):
        self.runtime = cfg.get("runtime", "podman")
        self.network = cfg.get("network", "none")
        self.repos = cfg.get("repos", {})

    def _call(self, *args: str) -> int:
        return subprocess.run([self.runtime, *args]).returncode

    def _must(self, *args: str) -> None:
        subprocess.run([self.runtime, *args], check=True)

    @staticmethod
    def image(repo: str) -> str:
        return f"factory/{repo.lower()}:warm"

    @staticmethod
    def name(key: str, repo: str) -> str:
        return f"factory-{key}-{repo}".lower()

    def build(self, repo: str, checkout: Path) -> None:
        cfg = self.repos[repo]
        temp = f"factory-build-{repo}".lower()
        self._call("rm", "-f", temp)
        try:
            self._must(
                "run",
                "--name",
                temp,
                "--network",
                cfg.get("build_network", self.network),
                "-v",
                f"{checkout.resolve()}:/src:ro",
                cfg["image"],
                "sh",
                "-ec",
                f"mkdir -p /warm && cp -a /src/. /warm && cd /warm && {cfg['setup']}",
            )
            self._must("commit", temp, self.image(repo))
        finally:
            self._call("rm", "-f", temp)

    def create(self, key: str, repo: str, checkout: Path) -> None:
        self._must(
            "run",
            "-d",
            "--name",
            self.name(key, repo),
            "--network",
            self.network,
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "-v",
            f"{checkout.resolve()}:{WORKDIR}",
            "-w",
            WORKDIR,
            self.image(repo),
            "sleep",
            "infinity",
        )

    def run(self, key: str, repo: str, command: list[str]) -> int:
        return self._call("exec", self.name(key, repo), *command)

    def snapshot(self, key: str, repo: str, tag: str) -> None:
        self._must("commit", self.name(key, repo), f"factory/{repo.lower()}:{key.lower()}-{tag}")

    def destroy(self, key: str, repo: str) -> None:
        self._must("rm", "-f", self.name(key, repo))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run a ticket's commands in a prebuilt container.")
    parser.add_argument("--config", default="factory.toml")
    sub = parser.add_subparsers(dest="cmd", required=True)
    build = sub.add_parser("build", help="refresh a repo's prebuilt image")
    build.add_argument("repo")
    build.add_argument("--checkout", type=Path)
    for name in ("create", "run", "snapshot", "destroy"):
        p = sub.add_parser(name)
        p.add_argument("key")
        p.add_argument("repo")
        if name == "create":
            p.add_argument("checkout", type=Path)
        elif name == "run":
            p.add_argument("command", nargs="+")
        elif name == "snapshot":
            p.add_argument("tag")
    args = parser.parse_args(argv)
    box = Sandbox(load_config(args.config).get("sandbox", {}))
    if args.cmd == "build":
        box.build(args.repo, args.checkout or Path("repos") / args.repo)
    elif args.cmd == "create":
        box.create(args.key, args.repo, args.checkout)
    elif args.cmd == "run":
        return box.run(args.key, args.repo, args.command)
    elif args.cmd == "snapshot":
        box.snapshot(args.key, args.repo, args.tag)
    else:
        box.destroy(args.key, args.repo)
    return 0


if __name__ == "__main__":
    sys.exit(main())
