"""Quick Replies, in a ticket's full context: messages a person sends often, one click from the text box."""

from factory.board_tab import FULL_CONTEXT, IN_A_TICKET, Extra

EXTRA = Extra(
    area=FULL_CONTEXT,
    keys={IN_A_TICKET: {"Q": "Save what is typed as a Quick Reply"}},
    style="""
.replies { display: flex; flex-basis: 100%; flex-wrap: wrap; gap: 6px; }
.replies > span { display: inline-flex; max-width: 100%; border: 1px solid var(--line); border-radius: 14px; }
.replies button { padding: 3px 10px; border: 0; background: none; font-size: 13px; }
.replies .use { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.replies .x { color: var(--dim); }
.replies .use + .x { padding-left: 0; }
""",
    script="""
{
  const FIRST = ["Go ahead.", "Change only what the ticket asks.", "Explain why you did it this way."];
  const box = make("div", {className: "replies"});
  const keep = make("button", {type: "button", textContent: "Save Reply"});
  addHot(keep, "Q");
  answer.prepend(box);
  const saved = () => JSON.parse(localStorage.getItem("quick-replies") ?? "null") ?? FIRST;

  function draw(replies) {
    localStorage.setItem("quick-replies", JSON.stringify(replies));
    box.replaceChildren(...replies.map((text) => {
      const use = make("button", {type: "button", className: "use x", textContent: text});
      const drop = make("button", {type: "button", className: "x", textContent: "\\u00d7", title: "Remove this reply"});
      drop.setAttribute("aria-label", `Remove ${text}`);
      use.addEventListener("click", () => {
        if (reply.disabled) return;
        reply.value = [reply.value.trim(), text].filter(Boolean).join(" ");
        reply.focus();
      });
      drop.addEventListener("click", () => draw(saved().filter((one) => one !== text)));
      return make("span", {}, use, drop);
    }), keep);
  }

  keep.addEventListener("click", () => {
    const text = reply.value.trim();
    if (!text) return say(answer, "Type the reply first.");
    draw([...saved().filter((one) => one !== text), text]);
  });
  draw(saved());
}
""",
)
