"""The served board's page: it updates in place, and a clicked ticket opens to show more and be acted on.

The page fetches the cards and changes only what differs, so nothing flickers
and what a person is typing stays put, even when its card moves to another
column. The server decides what a card says and which calls it offers.
"""

LIVE_STYLE = """
header { position: sticky; top: 0; z-index: 1; margin: -20px -20px 16px; padding: 12px 20px; background: var(--bg);
  border-bottom: 1px solid var(--line); align-items: center; }
header form { display: flex; flex-wrap: wrap; gap: 8px 12px; align-items: center; margin-left: auto; }
header form + form { margin-left: 0; }
select { max-width: 340px; }
.held { color: var(--dim); }
.held[data-full=yes] { color: var(--needs); font-weight: 600; }
.limits { display: flex; flex-wrap: wrap; gap: 4px 20px; flex-basis: 100%; font-size: 13px; }
.limits:empty { display: none; }
.limits span { color: var(--dim); }
meter { width: 120px; vertical-align: middle; }
input, button, select { font: inherit; color: inherit; background: var(--bg); border: 1px solid var(--dim);
  border-radius: 6px; padding: 6px 10px; }
button { cursor: pointer; }
button:disabled { opacity: .5; cursor: default; }
:focus-visible { outline: 2px solid var(--needs); outline-offset: 2px; }
article { cursor: pointer; }
article:hover { box-shadow: 0 2px 8px rgb(0 0 0 / .15); }
h3 button { padding: 0; border: 0; background: none; font-weight: inherit; text-align: left; min-width: 0;
  overflow-wrap: anywhere; }
article form { margin-top: 10px; padding-top: 10px; border-top: 1px solid var(--line); cursor: auto; }
article form > div { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 8px; }
article input { flex: 1; min-width: 0; font-size: 16px; }
article:not(.open) .more { display: none; }
article:not(.open) .body p { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; margin: 0;
  overflow: hidden; }
article.open { outline: 2px solid var(--ink); outline-offset: 2px; box-shadow: 0 6px 20px rgb(0 0 0 / .25); }
a { color: inherit; }
[hidden] { display: none !important; }
[role=status]:empty { display: none; }
"""

SCRIPT = """
const main = document.querySelector("main");
const bar = document.querySelector("#all");
const picker = document.querySelector("#claim");
const upNext = picker.querySelector("select");
const claim = picker.querySelector("button");
const held = picker.querySelector(".held");
const limits = document.querySelector("#limits");
const everything = bar.querySelector("button");
const updated = document.querySelector("#updated");
const NAMES = {takeback: "Take Back", handoff: "Hand to the Factory", halt: "Halt", resume: "Resume",
  cleaned: "Cleaned Up"};
const cards = new Map();
const columns = new Map();
let asked = 0;
let opened = null;
let offers = "";
let bars = "";
const GOOD_NEWS_MS = 8000;
const fading = new Map();

function make(tag, fields = {}, ...inside) {
  const node = Object.assign(document.createElement(tag), fields);
  node.append(...inside);
  return node;
}

function set(node, name, value) {
  if (node[name] !== value) node[name] = value;
}

async function call(form, key, line) {
  const status = form.querySelector("[role=status]");
  const buttons = [...form.querySelectorAll("button")];
  clearTimeout(fading.get(form));
  status.textContent = "Working on it...";
  for (const button of buttons) button.disabled = true;
  let done = false;
  try {
    const answer = await fetch("", {method: "POST", body: new URLSearchParams({key, line})});
    done = answer.ok;
    status.textContent = await answer.text();
  } catch {
    status.textContent = "The board has stopped, so this was not sent.";
  }
  if (done && !status.textContent.includes(" But: ")) {
    fading.set(form, setTimeout(() => { status.textContent = ""; }, GOOD_NEWS_MS));
  }
  for (const button of buttons) button.disabled = false;
  await refresh();
  return done;
}

function makeCard(key) {
  const toggle = make("button", {type: "button", ariaExpanded: "false"});
  const age = make("span");
  const body = make("div", {className: "body"});
  const input = make("input", {name: "line", autocomplete: "off", ariaLabel: `Message or command for ${key}`});
  const calls = make("div");
  const status = make("p");
  status.setAttribute("role", "status");
  const entry = make("div", {}, input, make("button", {textContent: "Send"}));
  const form = make("form", {hidden: true}, entry, calls, status);
  const node = make("article", {}, make("h3", {}, toggle, age), body, form);

  function show(open) {
    if (open && opened) opened(false);
    opened = open ? show : null;
    form.hidden = !open;
    node.classList.toggle("open", open);
    toggle.ariaExpanded = String(open);
    if (open) input.focus({preventScroll: true});
  }
  node.addEventListener("click", (event) => {
    if (!form.contains(event.target) && !event.target.closest("a") && !String(getSelection())) show(form.hidden);
  });
  node.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || form.hidden) return;
    show(false);
    toggle.focus({preventScroll: true});
  });
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const line = input.value;
    if (line.trim() && await call(form, key, line) && input.value === line) input.value = "";
    input.focus({preventScroll: true});
  });

  let shown = "";
  let offered = null;
  function update(fresh) {
    set(toggle, "textContent", fresh.querySelector("h3").firstChild.data);
    set(age, "textContent", fresh.querySelector("h3 span").textContent);
    set(node.dataset, "kind", fresh.dataset.kind);
    const text = fresh.querySelector(".body").innerHTML;
    if (text !== shown) body.innerHTML = shown = text;
    const hint = fresh.dataset.driver === "you" ? "You are driving. Hand it over to message its agent"
      : "Message its agent";
    set(input, "placeholder", fresh.dataset.calls === "cleaned" ? "This ticket is closed" : hint);
    if (fresh.dataset.calls === offered) return;
    offered = fresh.dataset.calls;
    calls.replaceChildren(...offered.split(" ").filter(Boolean).map((name) => {
      const button = make("button", {type: "button", textContent: NAMES[name]});
      button.addEventListener("click", async () => {
        await call(form, key, name);
        input.focus({preventScroll: true});
      });
      return button;
    }));
  }
  return {node, update, close: () => form.hidden || show(false)};
}

function makeColumn(fresh) {
  const head = make("h2"), list = make("div"), legend = document.adoptNode(fresh.querySelector(".legend"));
  const none = make("p", {className: "none", textContent: "Nothing here"});
  main.append(make("section", {}, head, legend, list, none));
  return {head, list, none};
}

function draw(fresh) {
  const focused = document.activeElement;
  const spot = [focused.selectionStart, focused.selectionEnd];
  const keys = new Set([...fresh.querySelectorAll("article")].map((article) => article.dataset.key));
  for (const [key, card] of cards) {
    if (!keys.has(key)) {
      card.close();
      card.node.remove();
      cards.delete(key);
    }
  }
  for (const section of fresh.querySelectorAll("section")) {
    const name = section.dataset.column;
    if (!columns.has(name)) columns.set(name, makeColumn(section));
    const {head, list, none} = columns.get(name);
    const articles = [...section.querySelectorAll("article")];
    set(head, "textContent", section.querySelector("h2").textContent);
    set(none, "hidden", articles.length > 0);
    articles.forEach((article, i) => {
      const key = article.dataset.key;
      if (!cards.has(key)) cards.set(key, makeCard(key));
      const card = cards.get(key);
      card.update(article);
      if (list.children[i] !== card.node) list.insertBefore(card.node, list.children[i] ?? null);
    });
  }
  if (focused !== document.activeElement && focused.isConnected) {
    focused.focus({preventScroll: true});
    if (spot[0] != null) focused.setSelectionRange(...spot);
  }
  const halted = fresh.dataset.halted === "yes";
  everything.value = halted ? "resume" : "halt";
  set(everything, "textContent", halted ? "Resume Everything" : "Halt Everything");
  set(updated, "textContent", `Updated ${fresh.dataset.updated}`);
}

function drawTop(fresh) {
  const left = fresh.querySelector(".limits").innerHTML;
  if (left !== bars) limits.innerHTML = bars = left;
  const count = fresh.querySelector(".held");
  set(held, "textContent", count.textContent);
  set(held.dataset, "full", count.dataset.full);
  set(claim, "disabled", count.dataset.full === "yes");
  const options = fresh.querySelector("select").innerHTML;
  if (options === offers || document.activeElement === upNext) return;
  const picked = upNext.value;
  upNext.innerHTML = offers = options;
  upNext.value = picked;
  if (upNext.selectedIndex < 0) upNext.value = "";
}

async function refresh() {
  const turn = ++asked;
  try {
    const answer = await fetch("cards");
    const text = await answer.text();
    if (turn !== asked) return;
    if (!answer.ok) throw new Error(answer.status);
    const fresh = new DOMParser().parseFromString(text, "text/html");
    drawTop(fresh);
    draw(fresh.querySelector("main"));
  } catch {
    if (turn === asked) set(updated, "textContent", "The board has stopped. What you see is old.");
  }
}

bar.addEventListener("submit", (event) => {
  event.preventDefault();
  call(bar, "", everything.value);
});

picker.addEventListener("submit", (event) => {
  event.preventDefault();
  upNext.blur();
  call(picker, "", `claim ${upNext.value}`);
});

async function watch() {
  await refresh();
  setTimeout(watch, Number(main.dataset.every) * 1000);
}
watch();
"""


def live_page(style: str, every: float, nonce: str) -> str:
    return ('<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            f"<title>Software Factory Board</title><style>{style}{LIVE_STYLE}</style></head><body>"
            '<header><h1>Software Factory Board</h1><p id="updated"></p>'
            '<form id="claim"><p role="status"></p><p class="held"></p><select required aria-label="Up next"></select>'
            '<button>Claim</button></form>'
            '<form id="all"><p role="status"></p><button value="halt">Halt Everything</button></form>'
            '<div id="limits" class="limits"></div></header>'
            f'<main data-every="{max(1, round(every))}"></main>'
            "<noscript>This page needs JavaScript. Run factory.board in a terminal instead.</noscript>"
            f'<script nonce="{nonce}">{SCRIPT}</script></body></html>\n')
