"""Remarks on a ticket's changes: say something about a line of the diff, and send them all to its agent at once."""

from factory.board_tab import FULL_CONTEXT, IN_A_TICKET, Extra

EXTRA = Extra(
    area=FULL_CONTEXT,
    keys={
        IN_A_TICKET: {
            "Arrow keys, M": "Pick a line in View Changes, and make a remark on it",
            "Shift+S": "Send the remarks to the ticket's agent, in View Changes",
        }
    },
    style="""
#changes pre span { cursor: pointer; }
#changes pre .picked { outline: 1px solid var(--blue); outline-offset: -1px; }
#changes .remark { display: flex; gap: 8px; align-items: center; margin: 4px 12px; padding: 6px 10px; max-width: 700px;
  background: var(--card); border: 1px solid var(--blue); border-radius: 6px; font: 14px system-ui, sans-serif;
  white-space: normal; overflow-wrap: anywhere; }
#changes .remark input { flex: 1; min-width: 0; padding: 5px 8px; }
#changes .remark p { flex: 1; margin: 0; }
#changes .send { justify-content: flex-end; }
#changes .send[hidden] { display: none; }
#changes .send p { margin: 0 auto 0 0; }
""",
    script="""
const box = document.querySelector("#changes");
if (!box) return;
const page = box.querySelector(".page"), said = make("p"), send = make("button", {textContent: "Send to the Agent"});
said.setAttribute("role", "status");
addHot(send, "Shift+S");
const form = make("form", {className: "bar send", hidden: true}, said, send);
box.append(form);
let remarks = [], ticket = "";

const lines = () => [...page.querySelectorAll("details[open] pre > span")];
const picked = () => page.querySelector(".picked");

function pick(line) {
  if (!line) return;
  picked()?.classList.remove("picked");
  line.classList.add("picked");
  line.scrollIntoView({block: "nearest"});
}

function whereIs(line) {
  let number = 0;
  for (const one of line.parentElement.querySelectorAll(":scope > span")) {
    const start = one.textContent.match(/^@@ -\\d+(?:,\\d+)? \\+(\\d+)/);
    if (start) number = Number(start[1]) - 1;
    else if (!one.matches(".del")) number++;
    if (one === line) break;
  }
  const several = page.querySelectorAll("h3").length > 1, file = line.closest("details");
  let repo = file;
  while (repo && !repo.matches("h3")) repo = repo.previousElementSibling;
  const name = file.querySelector("summary code").textContent;
  return `${several ? `${repo.firstChild.data.trim()}: ` : ""}${name}:${Math.max(1, number)}`;
}

function draw() {
  form.hidden = !remarks.length;
  set(said, "textContent", `${remarks.length} remark${remarks.length === 1 ? "" : "s"}, not sent yet`);
}

function keep(line, text) {
  const drop = make("button", {type: "button", className: "x", textContent: "\\u00d7", title: "Remove this remark"});
  drop.setAttribute("aria-label", "Remove this remark");
  const node = make("div", {className: "remark"}, make("p", {textContent: text}), drop);
  const one = {where: whereIs(line), code: line.textContent.trim(), text, node};
  remarks.push(one);
  drop.addEventListener("click", () => {
    remarks = remarks.filter((other) => other !== one);
    node.remove();
    draw();
  });
  line.after(node);
  draw();
}

function putBack() {
  const all = [...page.querySelectorAll("pre > span")];
  for (const {where, code, node} of remarks) {
    const line = all.find((one) => one.textContent.trim() === code && whereIs(one) === where);
    if (line) line.after(node);
    else page.prepend(node);
  }
}

function ask(line) {
  page.querySelector(".remark input")?.closest(".remark").remove();
  if (reply.disabled) {
    form.hidden = false;
    said.textContent = "This ticket has no agent to tell.";
    return;
  }
  const input = make("input", {placeholder: "What should change here? Enter keeps it, Escape drops it"});
  input.setAttribute("aria-label", "Remark on this line");
  const open = make("div", {className: "remark"}, input);
  line.after(open);
  input.focus();
  input.addEventListener("keydown", (event) => {
    if (event.isComposing || event.key !== "Enter" && event.key !== "Escape") return;
    event.preventDefault();
    event.stopPropagation();
    const text = input.value.trim();
    open.remove();
    if (event.key === "Enter" && text) keep(line, text);
    box.focus();
  });
}

page.addEventListener("click", ({target}) => {
  if (!target.matches("pre > span") || String(getSelection())) return;
  pick(target);
  ask(target);
});
box.addEventListener("keydown", (event) => {
  if (event.target.matches(TYPING) || event.ctrlKey || event.metaKey || event.altKey) return;
  const hot = hotName(event);
  if (hot === "ARROWDOWN" || hot === "ARROWUP") {
    const shown = lines(), at = shown.indexOf(picked());
    pick(at < 0 ? shown[0] : shown[at + (hot === "ARROWDOWN" ? 1 : -1)]);
  } else if (hot === "M" && picked()) {
    ask(picked());
  } else return;
  event.preventDefault();
  event.stopPropagation();
});
form.addEventListener("submit", (event) => {
  event.preventDefault();
  const told = remarks.map(({where, code, text}) => (
    `- ${where} \\`${code.replaceAll("\\`", "'").slice(0, 120)}\\`: ${text}`));
  once(form, async () => {
    if (!await call(form, ticket, `Remarks on your changes:\\n${told.join("\\n")}`)) return;
    for (const {node} of remarks) node.remove();
    say(answer, `Sent ${told.length} remark${told.length === 1 ? "" : "s"}. Its agent reads them next.`, true);
    remarks = [];
    draw();
  });
});
new MutationObserver(() => {
  if (!page.querySelector("pre") || page.contains(remarks[0]?.node)) return;
  if (ticket !== context.dataset.key) remarks = [];
  ticket = context.dataset.key;
  putBack();
  draw();
}).observe(page, {childList: true});
""",
)
