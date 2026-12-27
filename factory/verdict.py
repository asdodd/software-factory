"""What a review decided, from REVIEW.md. Small models don't always keep to the format, so prose is read too."""

import json
import re
from dataclasses import dataclass, field

BLOCK = re.compile(r'\{\s*"verdict"')
SAID = re.compile(r"\bverdict\b\W*(approve|changes[ _]needed)", re.IGNORECASE)
FINDING = re.compile(r"^\W*(?:blocking|minor)\b\W*[,:(](?!\W*(?:0|no|none)\b)", re.IGNORECASE | re.MULTILINE)


@dataclass(frozen=True)
class Verdict:
    major: bool
    findings: bool
    block: dict | None = field(default=None, compare=False)


def read_verdict(text: str, before: str = "") -> Verdict | None:
    """The last verdict that this review added to what the file held `before`, or None without one."""
    new = text.removeprefix(before)
    for found in reversed(list(BLOCK.finditer(new))):
        try:
            block, _ = json.JSONDecoder().raw_decode(new, found.start())
        except json.JSONDecodeError:
            continue
        major = block["verdict"] == "changes_needed"
        return Verdict(major, major or bool(block.get("findings")), block)
    said = SAID.findall(new)
    if not said:
        return None
    major = said[-1].lower() != "approve"
    return Verdict(major, major or bool(FINDING.search(new)))
