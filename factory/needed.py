"""Which of the settings that only the person can know are missing. It reads the settings and asks no service."""

from factory import choosing, services
from factory.config import PREFIX
from factory.remote import Issue

ADDRESSED = ("gitlab", "bitbucket")
"""The code tools that have no address of their own."""

LACKING = {
    "agent.models.work": ("The Build Model isn't set", "Picking models by itself starts from it."),
    "agent.models.review": ("The Review Model isn't set", "Picking models by itself starts from it."),
    "agent.choose.ranking": ("The Model Ranking is empty", "Picking models by itself goes by it."),
}


def missing(cfg: dict) -> list[Issue]:
    """Each with the setting that fills it. The kit's made-up tickets file needs none of them."""
    try:
        return _missing(cfg)
    except (AttributeError, TypeError):
        return []


def _missing(cfg: dict) -> list[Issue]:
    code, tickets, scope = (cfg.get(name, {}) for name in ("code", "tickets", "scope"))
    found = [
        Issue(text=LACKING[name][0], fix=LACKING[name][1], stops=["Agents"], setting=name)
        for name in choosing.lacking(cfg.get("agent", {}))
    ]
    if tickets.get("kind") == services.FILE:
        return found

    def need(setting: str, text: str, fix: str) -> None:
        section = setting.partition(".")[0]
        tool = services.names(cfg)[0 if section == "tickets" else -1]
        stops = [tool, "Agents"] if section in ("code", "tickets") else ["Agents"]
        found.append(Issue(text=text, fix=fix, stops=stops, setting=setting))

    kind = code.get("kind")
    if not kind:
        need("code.kind", "The code tool isn't set", "Pick where your code is.")
    elif kind in ADDRESSED and not code.get("url"):
        need("code.url", "The code tool's address isn't set", "Give it, such as https://gitlab.example.com.")
    ticket = tickets.get("kind") or (kind if kind in services.TICKETS else None)
    if kind in services.CODE and ticket not in services.TICKETS:
        need("tickets.kind", "The ticket tool isn't set", "Pick where your tickets are.")
    apart = ticket != kind
    if (ticket == "jira" or (ticket == "gitlab" and apart)) and not tickets.get("url"):
        need("tickets.url", "The ticket tool's address isn't set", "Give it, such as https://jira.example.com.")
    if ticket in PREFIX and apart and kind in services.CODE and not tickets.get("issues"):
        need("tickets.issues", "The repo that holds the tickets isn't set", "Give its path, such as team/tickets.")
    if not scope.get("user"):
        need("scope.user", "Your username isn't set", "Give the one you have in the ticket tool.")
    repos = scope.get("repos")
    if not repos:
        need("scope.repos", "No repo is set", "Give each repo's path, such as team/portal.")
    elif kind in services.CODE and not set(repos) & set(services.projects(cfg)):
        need("scope.repos", f"No path is set for repo {', '.join(repos)}", "Give it as name=path.")
    if ticket == "jira" and not scope.get("projects"):
        need("scope.projects", "No Jira project is set", "Give each project's key, such as PROJ.")
    return found
