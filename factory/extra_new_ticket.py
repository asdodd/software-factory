"""New Ticket on Up Next: fill in a form to make a ticket for the factory."""

import json

from factory.board_tab import UP_NEXT, Extra, Source, Step, Task
from factory.config import load_config
from factory.tracker import Scope


def _repos(source: Source, now: float) -> str:
    return json.dumps(sorted(Scope.from_config(load_config(source.config).get("scope")).repos))


EXTRA = Extra(
    area=UP_NEXT,
    views={"repos": _repos},
    keys={"ready": {"N": "Makes a new ticket"}},
    style="""
#ready .new { font-weight: 600; }
""",
    dialogs="""
<dialog id="new-ticket" class="small editor" closedby="none" tabindex="-1"><div class="bar"><h2>New Ticket</h2>
<button type="button" data-close data-hot="X" class="x" aria-label="Close" title="Close">&times;</button></div>
<div class="page"><form>
<label>Title <input name="title" maxlength="120" required placeholder="Sort the users table by any column"></label>
<label>Repo to Start In <select name="repo"></select></label>
<label>Description <textarea name="what" rows="6" maxlength="12000" required
placeholder="What to change, and why"></textarea></label>
<label>Acceptance Criteria <textarea name="done" rows="4" maxlength="6000" required
placeholder="One thing to check on each line"></textarea></label>
<label class="check"><input type="checkbox" name="claim">Claim It Too</label>
<p role="status"></p><p class="calls"><button data-label="Ctrl &#8629;"
aria-keyshortcuts="Control+Enter">Make Ticket</button></p></form></div></dialog>
""",
    script="""
{
  const box = document.querySelector("#new-ticket"), form = box.querySelector("form"), {elements} = form;
  const open = make("button", {type: "button", className: "new", textContent: "New Ticket"});
  addHot(open, "N");
  ready.querySelector(".bar .when").before(open);
  open.style.marginLeft = "auto";
  ready.querySelector(".bar .when").style.marginLeft = 0;

  open.addEventListener("click", async () => {
    const names = JSON.parse(await look("repos") ?? "[]"), picked = elements.repo.value;
    elements.repo.replaceChildren(new Option("The Agent Decides", ""), ...names.map((name) => new Option(name)));
    if (names.includes(picked)) elements.repo.value = picked;
    elements.claim.disabled = held.dataset.full === "yes";
    if (elements.claim.disabled) elements.claim.checked = false;
    say(form, "");
    delete form.dataset.suggested;
    popUp(box);
    elements.title.focus();
  });
  box.addEventListener("keydown", (event) => {
    if (event.key !== "Enter" || !(event.ctrlKey || event.metaKey) || event.isComposing) return;
    event.preventDefault();
    form.requestSubmit();
  });
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const done = elements.done.value.split("\\n").map((line) => line.trim()).filter(Boolean)
      .map((line) => line.startsWith("- ") ? line : `- ${line}`).join("\\n");
    const asked = {title: elements.title.value, repo: elements.repo.value, claim: elements.claim.checked,
      suggested: JSON.parse(form.dataset.suggested ?? "[]"),
      text: `${elements.what.value.trim()}\\n\\n## Acceptance criteria\\n\\n${done}`};
    once(form, async () => {
      let said = "";
      if (!await call(form, "", `new ${JSON.stringify(asked)}`, (text) => { said = text; })) return;
      box.close();
      form.reset();
      say(ready, said, true);
      await renew("ready --now");
      say(ready, said, true);
    });
  });
}
""",
    tour=(
        Step(
            "ready",
            "New Ticket",
            "Fill in a form to make a ticket without leaving the board.",
            at="#ready .new",
            needs="#ready .new",
            order=20,
            task=Task(
                "Click New Ticket to see the form, then close it with the X.",
                "#ready .new",
            ),
        ),
    ),
)
