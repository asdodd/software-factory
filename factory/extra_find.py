"""Go to Anything: type part of a ticket's or a page's name, and Enter goes there."""

from factory.board_tab import EVERYWHERE, WHOLE_BOARD, Extra

EXTRA = Extra(
    area=WHOLE_BOARD,
    keys={EVERYWHERE: {"G": "Go to Anything: a ticket or a page, from anywhere"}},
    style="""
#find { width: min(640px, 94vw); margin-top: 12vh; }
#find input { box-sizing: border-box; width: 100%; padding: 10px 12px; font-size: 16px; }
#find ul { max-height: 50vh; margin: 10px 0 0; padding: 0; overflow-y: auto; list-style: none; }
#find li { display: flex; gap: 12px; padding: 8px 12px; border-radius: 6px; cursor: pointer; overflow-wrap: anywhere; }
#find li span { flex: none; margin-left: auto; color: var(--dim); font-size: 13px; }
#find li[aria-selected=true] { background: var(--bg); outline: 1px solid var(--blue); outline-offset: -1px; }
""",
    dialogs="""
<dialog id="find" class="small" tabindex="-1"><div class="bar"><h2>Go to Anything</h2>
<button type="button" data-close data-hot="X" class="x" aria-label="Close" title="Close">&times;</button></div>
<div class="page"><input type="search" role="combobox" aria-expanded="true" aria-controls="find-list" autocomplete="off"
aria-label="Find a ticket or a page" placeholder="A ticket, its title, or a page">
<ul id="find-list" role="listbox"></ul>
</div></dialog>
""",
    script="""
const MOST = 12;
const box = document.querySelector("#find"), input = box.querySelector("input"), list = box.querySelector("ul");
const open = make("button", {type: "button", title: "Go to Anything"});
const icon = side.querySelector("[data-toggle] svg").cloneNode();
icon.innerHTML = '<circle cx="10.5" cy="10.5" r="6.5"/><path d="M15.5 15.5L21 21"/>';
open.append(icon, make("span", {textContent: "Go to Anything"}));
addHot(open, "G");
side.querySelector("[data-toggle]").after(open);
let shown = [], at = 0;

const row = (page, tr) => ({name: `${tr.children[1].textContent}: ${tr.children[2].textContent}`,
  where: side.querySelector(`[data-page=${page}] span`).textContent, go() {
    filter.value = tr.children[1].textContent;
    applyFilter();
    location.hash = page;
  }});

function everything() {
  const found = [...cards].map(([key, {node}]) => ({name: node.querySelector("h3 button").textContent,
    where: "Dashboard", go: () => openContext(key)}));
  for (const page of ["ready", "done"]) {
    for (const tr of PAGES[page].querySelectorAll("tbody tr")) if (tr.children.length > 2) found.push(row(page, tr));
  }
  for (const button of side.querySelectorAll("[data-page]")) {
    found.push({name: button.querySelector("span").textContent, where: "Page", go: () => button.click()});
  }
  return found;
}

function mark() {
  [...list.children].forEach((one, i) => { one.ariaSelected = String(i === at); });
  list.children[at]?.scrollIntoView({block: "nearest"});
  if (list.children[at]?.id) input.setAttribute("aria-activedescendant", list.children[at].id);
}

function go(one) {
  if (!one) return;
  box.close();
  one.go();
}

function draw() {
  const words = input.value.toLowerCase().split(/\\s+/).filter(Boolean);
  shown = everything().filter((one) => words.every((word) => one.name.toLowerCase().includes(word))).slice(0, MOST);
  at = 0;
  list.replaceChildren(...shown.map((one, i) => {
    const item = make("li", {id: `find-${i}`}, one.name, make("span", {textContent: one.where}));
    item.setAttribute("role", "option");
    item.addEventListener("click", () => go(one));
    return item;
  }));
  if (!shown.length) list.append(make("li", {textContent: "Nothing has that name"}));
  mark();
}

open.addEventListener("click", async () => {
  input.value = "";
  popUp(box);
  input.focus();
  draw();
  await Promise.all(tables.filter(({page}) => page === ready || page === done).map((table) => table.load()));
  if (!box.open) return;
  const picked = at && shown[at];
  draw();
  if (picked) at = Math.max(0, shown.findIndex(({name, where}) => name === picked.name && where === picked.where));
  mark();
});
input.addEventListener("input", draw);
input.addEventListener("keydown", (event) => {
  if (event.isComposing) return;
  if (event.key === "ArrowDown" || event.key === "ArrowUp") {
    event.preventDefault();
    at = Math.max(0, Math.min(shown.length - 1, at + (event.key === "ArrowDown" ? 1 : -1)));
    mark();
  } else if (event.key === "Enter") {
    event.preventDefault();
    go(shown[at]);
  }
});
box.addEventListener("cancel", (event) => event.preventDefault());
""",
)
