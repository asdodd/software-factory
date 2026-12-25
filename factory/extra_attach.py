"""Copy Terminal Command, in a ticket's full context: the command that opens its agent's conversation."""

import json
import shlex

from factory.board_tab import Extra
from factory.version import KIT

EXTRA = Extra(
    keys={"T": "Copy Terminal Command, in a ticket's full context: it opens the agent's conversation"},
    script=f"const attachFrom = {json.dumps(f'cd {shlex.quote(str(KIT))} && python3 -m factory attach ')};\n" + """
const terminal = make("button", {type: "button", className: "terminal", textContent: "Copy Terminal Command"});
addHot(terminal, "T");
context.querySelector(".bar h2").after(terminal);
terminal.addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText(attachFrom + context.dataset.key);
    say(context, "Copied. Paste it in a terminal on this computer.", true);
  } catch {
    say(context, "The browser did not allow copying.");
  }
});
""",
)
