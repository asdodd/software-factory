"""Whether agents may start and tickets be claimed: the settings that are needed are there, and nothing says that
they are wrong. A tool that can't be asked right now proves nothing wrong."""

from factory import git_access, knob_checks, needed, services
from factory.remote import Issue

ASKED = ("scope.user", "scope.repos", "scope.projects")


def unmet(cfg: dict) -> list[Issue]:
    if found := needed.missing(cfg):
        return found
    if cfg.get("tickets", {}).get("kind") == services.FILE or "code" not in cfg:
        return []
    given = {name: cfg.get("scope", {}).get(name.partition(".")[2]) for name in ASKED}
    checked = knob_checks.look(cfg, {name: value for name, value in given.items() if value}, git=False)
    bad = [
        Issue(text=said["why"].rstrip("."), fix="", stops=["Agents"], setting=name)
        for name, said in checked.items()
        if said["state"] == knob_checks.BAD
    ]
    return bad or [one.issue for one in git_access.problems(cfg) if one.denied]
