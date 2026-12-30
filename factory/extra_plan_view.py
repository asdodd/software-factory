"""Open and Open Project: on Plan Work, show a ticket or the whole project with its diagrams."""

from factory.board_tab import OTHER_PAGES, Extra

EXTRA = Extra(
    area=OTHER_PAGES,
    page="planning",
    keys={
        "planning": {
            "Enter": "Opens the ticket. Double-click works too",
            "O, R": "Opens the ticket or the project",
            "Left, Right": "Shows the previous or next ticket",
        }
    },
    style="""
dialog#plan-view .page { display: flex; flex-direction: column; gap: 14px; overflow-wrap: anywhere; }
dialog#plan-view .page > * { flex: none; margin: 0; }
dialog#plan-view .page > :empty { display: none; }
dialog#plan-view form { display: grid; gap: 10px; }
dialog#plan-view form label, dialog#plan-view .diagram label { display: grid; gap: 4px; font-size: 13px;
  color: var(--dim); }
dialog#plan-view label[hidden] { display: none; }
dialog#plan-view form :is(input, textarea, select), dialog#plan-view .diagram textarea { width: 100%;
  box-sizing: border-box; color: var(--ink); }
dialog#plan-view h4 { margin: 0 0 6px; font-size: 14px; }
dialog#plan-view dl { margin: 0; }
dialog#plan-view dt { color: var(--dim); font-size: 12px; }
dialog#plan-view dd { margin: 0 0 10px; }
dialog#plan-view .opens { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; margin: 0 0 6px; }
dialog#plan-view :is(.opens, ol) button { margin: 0; text-align: left; white-space: normal; }
dialog#plan-view ol { display: grid; gap: 6px; margin: 0; padding-left: 26px; }
dialog#plan-view ol span { margin-left: 8px; color: var(--dim); font-size: 13px; }
dialog#plan-view .hint:not(:empty) { display: grid; gap: 8px; padding: 12px; border: 1px dashed var(--purple);
  border-radius: 6px; }
dialog#plan-view .diagrams { display: grid; gap: 18px; }
dialog#plan-view .pair { display: grid; grid-template-columns: minmax(0, 2fr) minmax(0, 3fr); gap: 10px;
  align-items: start; margin-bottom: 6px; }
dialog#plan-view .dg-box { overflow: auto; padding: 6px; background: var(--bg); border: 1px solid var(--line);
  border-radius: 6px; }
dialog#plan-view .pair.alone { grid-template-columns: minmax(0, 1fr); }
dialog#plan-view .diagram textarea { font: 12px ui-monospace, monospace; white-space: pre; }
@media (max-width: 900px) { dialog#plan-view .pair { grid-template-columns: minmax(0, 1fr); } }
""",
    dialogs="""
<dialog id="plan-view" class="drawer" tabindex="-1"><div class="bar"><h2></h2>
<button type="button" data-go="-1" data-label="&#8592;">Previous</button>
<button type="button" data-go="1" data-label="&#8594;">Next</button>
<button type="button" data-close data-hot="X" class="x" aria-label="Close" title="Close">&times;</button></div>
<div class="page"><p role="status"></p><p class="facts"></p><form autocomplete="off">
<label data-for="ticket">Title <input name="title" maxlength="120"></label>
<label data-for="ticket">Repo <select name="repo"></select></label>
<label data-for="ticket">Description <textarea name="text" rows="6" maxlength="20000"></textarea></label>
<label data-for="ticket">Acceptance Criteria <textarea name="done" rows="4" maxlength="20000"></textarea></label>
<label data-for="project">Plan Name <input name="name" maxlength="80"></label>
<label data-for="project">Description <textarea name="description" rows="4" maxlength="20000"></textarea></label>
<label data-for="project">Architecture <textarea name="architecture" rows="8" maxlength="20000"></textarea></label>
</form><div class="made"></div><div class="waits"></div><div class="hint"></div><div class="diagrams"></div>
<div class="list"></div></div></dialog>
""",
    script="""
const page = document.querySelector("#planning"), api = page?.planning;
if (!api) return;
const box = document.querySelector("#plan-view"), body = box.querySelector(".page"), form = box.querySelector("form");
const {elements} = form, part = (name) => box.querySelector(`.${name}`);
const NAMES = {title: "Title", repo: "Repo", text: "Description", done: "Acceptance Criteria"};
const openOne = make("button", {type: "button", textContent: "Open"});
const openAll = make("button", {type: "button", textContent: "Open Project"});
openAll.dataset.openProject = "";
addHot(openOne, "O");
addHot(openAll, "R");
openOne.disabled = openAll.disabled = true;
page.querySelector(".tools").prepend(openOne, openAll);
let shown = "";

const find = (id) => api.box(id) ?? api.added().find((one) => one.id === id);
const target = () => (shown ? find(shown) : api.plan);
const called = (one) => (one.ticket ? `${one.ticket} ` : "") + (one.title || "Untitled Ticket");

/* The tickets in the order they can be built: by how many come before, then as they are drawn. */
function order() {
  const links = api.plan.links, depth = new Map();
  const deep = (id) => {
    if (!depth.has(id)) {
      depth.set(id, 0);
      depth.set(id, Math.max(0, ...links.filter(([, then]) => then === id).map(([first]) => deep(first) + 1)));
    }
    return depth.get(id);
  };
  return [...api.plan.boxes, ...api.added()].sort((a, b) => deep(a.id) - deep(b.id) || a.y - b.y || a.x - b.x);
}

/* Built again only when what it shows changes, so a button keeps the focus and a text box its place. */
function put(node, shows, build) {
  const now = JSON.stringify([shown, shows]);
  if (node.dataset.shows === now) return;
  node.dataset.shows = now;
  node.replaceChildren(...build());
}

function button(text, does, hot) {
  const made = make("button", {type: "button", textContent: text});
  if (hot) addHot(made, hot);
  made.addEventListener("click", () => does(made));
  return made;
}

function picture(node, text) {
  const source = api.picture(text);
  if (source !== undefined && node.dataset.md !== source) node.dataset.md = source;
}

function framed(text) {
  const node = make("div", {className: "dg-box"});
  picture(node, text);
  return node;
}

const heading = (one) => `${one.kind === "flow" ? "Flow" : "Architecture"}${one.title ? `: ${one.title}` : ""}`;

function drawDiagrams(editable) {
  const list = target().diagrams ?? [];
  put(part("diagrams"), [editable, list.map((one) => [one.kind, one.title])], () => list.map((one, n) => {
    const pair = make("div", {className: editable ? "pair" : "pair alone"});
    if (editable) {
      const text = make("textarea", {rows: 10, maxLength: 4000, spellcheck: false});
      text.addEventListener("input", () => api.change(() => { target().diagrams[n].text = text.value; },
        `field ${shown} diagram ${n}`));
      pair.append(make("label", {}, "Text", text));
    }
    pair.append(make("div", {className: "dg-box"}));
    const section = make("section", {className: "diagram"}, make("h4", {textContent: heading(one)}), pair);
    if (editable) {
      section.append(button("Remove Diagram", (self) => {
        if (sure(self, "Remove")) api.change(() => target().diagrams.splice(n, 1));
        if (!self.isConnected) box.focus();
      }));
    }
    return section;
  }));
  part("diagrams").querySelectorAll(".diagram").forEach((section, n) => {
    const text = section.querySelector("textarea");
    if (text && document.activeElement !== text && text.value !== list[n].text) text.value = list[n].text;
    picture(section.querySelector(".dg-box"), list[n].text);
  });
}

function drawHint(one) {
  const hint = shown ? api.hint(shown) : null, redrawn = shown ? null : api.newDrawings();
  const drawings = redrawn ?? (hint?.diagrams
    && JSON.stringify(hint.diagrams) !== JSON.stringify(one.diagrams ?? []) ? hint.diagrams : []);
  const waiting = drawings.filter((each) => api.picture(each.text) === undefined).length;
  put(part("hint"), [hint, drawings, waiting, shown && !api.box(shown)], () => {
    if (!hint && !redrawn) return [];
    const list = make("dl");
    for (const [name, label] of Object.entries(NAMES)) {
      if (hint?.[name] && (hint.new || hint[name] !== one[name])) {
        list.append(make("dt", {textContent: label}), blockMd("dd", hint[name]));
      }
    }
    const use = button(redrawn ? "Use These" : hint.new ? "Add It" : "Use This", () => {
      if (redrawn) api.take([], [], redrawn);
      else api.take([hint]);
      box.focus();
    }, "Y");
    const leave = button("Leave It", () => {
      api.leave(redrawn ? "diagrams" : hint.id);
      box.focus();
    });
    return [make("h4", {textContent: "An Agent Suggests"}), api.naming("div", hint?.why ?? ""), list,
      ...drawings.flatMap((each) => [make("h4", {textContent: heading(each)}), framed(each.text)]),
      make("div", {className: "opens"}, use, leave)];
  });
}

function opens(label, ids) {
  const found = ids.map(find).filter(Boolean);
  return make("div", {className: "opens"}, make("b", {textContent: label}),
    ...(found.length ? found.map((one) => button(called(one), () => show(one.id))) : ["Nothing"]));
}

function render() {
  const plan = api.plan, one = plan && target();
  if (!one) return box.close();
  const list = order(), at = list.findIndex((each) => each.id === shown);
  const fixed = Boolean(shown) && (Boolean(one.ticket) || !api.box(shown) || api.sample);
  const suggested = shown && !api.box(shown);
  set(box.querySelector("h2"), "textContent", !shown ? "Project" : one.ticket ?? (suggested ? "Suggested Ticket"
    : "Ticket"));
  for (const field of elements) field.disabled = api.sample;
  box.querySelector("[data-go='-1']").disabled = at <= 0;
  box.querySelector("[data-go='1']").disabled = at >= list.length - 1;
  const found = shown ? api.progress(shown) : null;
  put(part("facts"), [shown && one.ticket, found], () => {
    if (!shown) return [];
    if (!one.ticket) return ["State: Not Made"];
    if (!/^https?:/.test(found?.url ?? "")) return ["State: ", found?.says ?? "Made"];
    const link = make("a", {href: found.url, target: "_blank", rel: "noopener noreferrer", textContent: one.ticket});
    return ["State: ", found.says, " \\u00b7 ", link];
  });
  for (const label of form.querySelectorAll("label")) {
    label.hidden = label.dataset.for !== (!shown ? "project" : fixed ? "" : "ticket");
  }
  const repos = [["", "The Agent Decides"], ...api.repos.map((name) => [name, name])];
  if (elements.repo.options.length !== repos.length) {
    elements.repo.replaceChildren(...repos.map(([value, text]) => new Option(text, value)));
  }
  for (const field of shown ? ["title", "repo", "text", "done"] : ["name", "description", "architecture"]) {
    const value = one[field] ?? "";
    if (document.activeElement !== elements[field] && elements[field].value !== value) elements[field].value = value;
  }
  put(part("made"), fixed ? Object.keys(NAMES).map((name) => one[name]) : null, () => {
    if (!fixed) return [];
    return [make("dl", {}, ...Object.entries(NAMES).flatMap(([name, label]) => [
      make("dt", {textContent: label}), blockMd("dd", one[name] || "None")]))];
  });
  const before = plan.links.filter(([, then]) => then === shown).map(([first]) => first);
  const after = plan.links.filter(([first]) => first === shown).map(([, then]) => then);
  put(part("waits"), shown && [before, after].map((ids) => ids.map((id) => find(id) && called(find(id)))), () =>
    (shown ? [opens("Waits For", before), opens("Waited On By", after)] : []));
  drawHint(one);
  drawDiagrams(!fixed && !api.sample);
  const listed = shown ? [] : list.map((each) => [each.id, called(each), api.progress(each.id)?.says ?? "Not Made"]);
  put(part("list"), listed, () => (shown ? [] : [make("h4", {textContent: "Tickets in Order"}),
    listed.length ? make("ol", {}, ...listed.map(([id, name, says]) => make("li", {},
      button(name, () => show(id)), make("span", {textContent: says})))) : "No tickets yet."]));
}

function show(id) {
  shown = id;
  for (const node of box.querySelectorAll("[data-shows]")) delete node.dataset.shows;
  if (id) api.choose(id);
  render();
  body.scrollTop = 0;
  box.focus();
}

function open(id) {
  if (!api.plan || api.busy) return;
  box.querySelector("[role=status]").textContent = "";
  if (!box.open) popUp(box);
  show(id);
}

function go(step) {
  const list = order(), at = list.findIndex((each) => each.id === shown);
  const next = list[at + step];
  if (next) show(next.id);
}

openOne.addEventListener("click", () => open(api.chosen));
openAll.addEventListener("click", () => open(""));
page.addEventListener("open-ticket", (event) => {
  event.preventDefault();
  open(event.detail);
});
page.querySelector("#planning-canvas").addEventListener("dblclick", (event) => {
  const node = event.target.closest(".plan-box");
  if (node) open(node.dataset.box);
});
page.addEventListener("drawn", () => {
  openOne.disabled = !api.chosen || api.busy;
  openAll.disabled = !api.plan || api.busy;
  if (box.open) render();
});
for (const step of box.querySelectorAll("[data-go]")) {
  step.addEventListener("click", () => go(Number(step.dataset.go)));
}
form.addEventListener("submit", (event) => event.preventDefault());
form.addEventListener("input", ({target: field}) => {
  api.change(() => { target()[field.name] = field.value; }, `field ${shown} ${field.name}`);
});
box.addEventListener("focusout", () => api.typed());
box.addEventListener("keydown", (event) => {
  if (event.ctrlKey || event.metaKey || event.altKey || event.isComposing) return;
  const typing = event.target.matches(TYPING);
  if (event.key === "Escape" && typing) {
    event.preventDefault();
    event.stopPropagation();
    box.focus();
  } else if (!typing && (event.key === "ArrowLeft" || event.key === "ArrowRight")
    && !event.target.closest(".dg-box")) {
    event.preventDefault();
    go(event.key === "ArrowLeft" ? -1 : 1);
  } else if (!typing && event.key in SCROLL && !event.target.closest(".dg-box")) {
    event.preventDefault();
    body.scrollBy({top: SCROLL[event.key]});
  }
});
const said = page.querySelector(".bar [role=status]");
new MutationObserver(() => {
  if (box.open) box.querySelector("[role=status]").textContent = said.textContent;
}).observe(said, {childList: true});
""",
)
