"""Which of the board's experiments its person switched off."""

import json
from pathlib import Path

from factory import board_tabs
from factory.store import features_off_path, write_atomic

RENAMED = {"extra_pick_features": "tab_pick_features", "extra_start": "tab_start"}
"""Files that were saved as switched off under a name they no longer have."""


def off(control: Path) -> frozenset[str]:
    try:
        found = json.loads(features_off_path(control).read_text())
    except (OSError, ValueError):
        return frozenset()
    return (
        frozenset(RENAMED.get(one, one) for one in found if isinstance(one, str))
        if isinstance(found, list)
        else frozenset()
    )


def command(control: Path, asked: str) -> str:
    """`asked` names the files of all that is off, with commas, or is `none`."""
    wanted = set() if asked == "none" else set(asked.split(","))
    unknown = wanted - {one.file for one in board_tabs.FEATURES}
    if unknown:
        raise SystemExit(f"there is no {', '.join(sorted(unknown))}")
    write_atomic(features_off_path(control), json.dumps(sorted(wanted)) + "\n")
    return f"{len(wanted)} off, {len(board_tabs.FEATURES) - len(wanted)} on."
