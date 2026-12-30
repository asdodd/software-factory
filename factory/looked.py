"""How an agent's look stands that a person asked for on Rough Tickets or Suggested Fixes, with its button."""

from html import escape
from pathlib import Path

from factory import investigate


def looked(state: str | Path, key: str, does: str, where: str) -> str:
    """`does` is the button's own attributes, and `where` is what the look could have found a change in."""
    look, going, error = investigate.standing(state, key)
    if look is None:
        return f'<button type="button" {does}>Investigate With an Agent</button>'
    if investigate.waits(look):
        if going:
            return "<p>An agent is looking into it.</p>"
        if error:
            return f'<p class="problem">The last try failed, so it tries again: {escape(error)}</p>'
        return "<p>An agent will look into it as soon as one is free.</p>"
    count = look.get("found", 0)
    said = (
        f'An agent looked into it and suggested {count} change{"s" if count > 1 else ""} on <a href="#recurring">'
        "Recurring Tasks</a>."
        if count
        else f"An agent looked into it and found nothing to change {where}."
    )
    return f'<p>{said}</p><button type="button" {does}>Investigate Again</button>'
