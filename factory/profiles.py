"""The one place that finds a repo's profile: the repo's own first, then this kit's."""

from collections.abc import Iterable
from pathlib import Path

from factory.mirror import git

KIT = Path(__file__).resolve().parent.parent
IN_REPO = ".software-factory/PROFILE.md"


def show(repo: str | Path, ref: str, path: str) -> str | None:
    """The file as of ref, or None when ref has no such file. A ref git can't read is an error."""
    listed = git("-C", repo, "ls-tree", ref, "--", path)
    listed.check_returncode()
    if not listed.stdout:
        return None
    shown = git("-C", repo, "show", f"{ref}:{path}")
    shown.check_returncode()
    return shown.stdout


def read(repo: str | Path, ref: str, branch_only: Iterable[str] = (), kit: Path | None = None) -> str:
    """The text of the repo's profile as of ref, or "" when it has none.

    A branch-only repo's profile is only ever the kit's. When the repo is the kit itself, the one
    it keeps in repo_profiles/ is read as of ref too: the copy on disk may be the branch under review.
    """
    name = Path(repo).resolve().name
    own = None if name in branch_only else show(repo, ref, IN_REPO)
    if own is not None:
        return own
    held = f"repo_profiles/{name}/PROFILE.md"
    if name not in branch_only and show(repo, ref, "repo_profiles/TEMPLATE.md") is not None:
        return show(repo, ref, held) or ""
    shipped = (kit or KIT) / held
    return shipped.read_text() if shipped.is_file() else ""
