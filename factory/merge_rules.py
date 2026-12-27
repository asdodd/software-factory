"""What an agent's command may never run: merging, approving and closing are a person's.

Changing this file takes a person's say-so in the ticket (factory.gates, "guarded files").
"""

DENY = "--disallowedTools"
NEVER = (
    "gh pr merge *",
    "gh pr review *--approve*",
    "gh issue close *",
    "gh api */merge",
    "gh api */merge *",
    "gh api * state=closed*",
    "gh api *mergePullRequest*",
    "gh api *closeIssue*",
    "glab mr merge *",
    "glab mr approve *",
    "glab issue close *",
    "glab api */merge",
    "glab api */merge *",
    "glab api */approve*",
    "glab api *state_event=close*",
    "acli jira workitem transition *",
    "jira issue move *",
    "curl */transitions*",
    "curl */merge",
    "curl */merge *",
    "curl *state_event=close*",
)


def deny(parts: list[str]) -> list[str]:
    """The command with merging, approving and closing denied, whatever its settings say. Only a person does those."""
    if DENY not in parts:
        return parts
    at = parts.index(DENY) + 1
    rules = [rule for rule in (f"Bash({command})" for command in NEVER) if rule not in parts[at]]
    return [*parts[:at], ",".join([parts[at], *rules]), *parts[at + 1 :]]
