"""The Plan Work page: draw tickets and what waits for what, have an agent plan them, make the tickets."""

import json
from html import escape

from factory import plans
from factory.board_tab import PLANNING, Source, Tab
from factory.config import load_config
from factory.plan_canvas import SCRIPT, STYLE
from factory.tracker import Scope


def _explored(source: Source, plan: str) -> dict:
    found = plans.explored(source.state, plan)
    return {**found, "running": "asked" in found and plans.running(source.state, plan)}


def view(source: Source, now: float) -> str:
    repos = sorted(Scope.from_config(load_config(source.config).get("scope")).repos)
    listed = [{**plan, "explored": _explored(source, plan["id"])} for plan in plans.every(source.control)]
    return f'<div data-plans="{escape(json.dumps({"plans": listed, "repos": repos}))}"></div>'


TAB = Tab(
    group=PLANNING,
    place=10,
    name="planning",
    title="Plan Work",
    icon=(
        '<rect x="3" y="4" width="7" height="5" rx="1"/><rect x="14" y="10" width="7" height="5" rx="1"/>'
        '<path d="M6.5 9v9.5H14M10 6.5h3a4.5 3.5 0 0 1 4.5 3.5"/>'
    ),
    view=view,
    bar="""<span class="field when"><select aria-label="Plan" data-hot="L" aria-keyshortcuts="L" name="plan"></select>
<kbd>L</kbd></span><button type="button" data-do="new" data-hot="N">New Plan</button>""",
    style=STYLE + """
.tab#planning .tools { display: flex; flex-wrap: wrap; gap: 8px; margin: 0 0 10px; }
.tab#planning .tools button { margin: 0; }
.tab#planning .tools .last { margin-left: auto; }
.tab#planning .tools .wish { flex: 1 1 200px; max-width: 420px; }
.tab#planning .tools .wish input { height: 100%; color: var(--ink); }
.tab#planning .work { display: grid; grid-template-columns: minmax(0, 1fr) 330px; gap: 14px; align-items: start; }
.tab#planning form { display: grid; gap: 10px; padding: 14px; background: var(--card); border: 1px solid var(--line);
  border-radius: 6px; }
.tab#planning form h3 { margin: 0; font-size: 15px; }
.tab#planning form label { display: grid; gap: 4px; font-size: 13px; color: var(--dim); }
.tab#planning form :is(input, textarea, select) { width: 100%; box-sizing: border-box; color: var(--ink); }
.tab#planning form p { margin: 0; color: var(--dim); font-size: 13px; white-space: pre-wrap; overflow-wrap: anywhere; }
.tab#planning .befores { display: flex; flex-wrap: wrap; gap: 6px; }
.tab#planning .befores button { margin: 0; padding: 2px 9px; font-size: 13px; text-align: left; white-space: normal; }
.tab#planning .suggested { display: grid; gap: 8px; padding: 12px; border: 1px dashed var(--purple);
  border-radius: 6px; }
.tab#planning .suggested h4 { margin: 0; color: var(--purple); font-size: 13px; }
.tab#planning .suggested dt { color: var(--dim); font-size: 12px; }
.tab#planning .suggested dd { margin: 0 0 8px; font-size: 13px; white-space: pre-wrap; overflow-wrap: anywhere; }
.tab#planning .suggested dl { margin: 0; }
.tab#planning .calls { display: flex; flex-wrap: wrap; gap: 8px; }
.tab#planning .calls button { margin: 0; }
.tab#planning .news { margin: 0 0 10px; padding: 10px 14px; border: 1px solid var(--purple); border-radius: 6px; }
.tab#planning .news.problem { border-color: var(--failed); }
.tab#planning .news ul { margin: 6px 0 0; padding-left: 20px; }
.tab#planning .news button { margin: 8px 8px 0 0; }
@media (max-width: 900px) {
  .tab#planning .work { grid-template-columns: minmax(0, 1fr); }
  .tab#planning .plan-canvas { height: 60vh; }
}
""",
    script="""
{
"""
    + SCRIPT
    + """
  const page = document.querySelector("#planning"), found = page.querySelector(".found");
  const picker = page.querySelector("[name=plan]"), top = page.querySelector(".bar");
  found.hidden = true;
  page.insertAdjacentHTML("beforeend", `<p class="none">No plan yet. Press New Plan and draw its tickets.
    Then draw an arrow from each ticket to the ones that wait for it.</p><div class="drawing" hidden><div class="tools">
    <button type="button" data-do="add" data-hot="A">Add Ticket</button>
    <button type="button" data-do="link" data-hot="C">Connect</button>
    <button type="button" data-do="tidy" data-hot="T">Tidy Up</button>
    <button type="button" data-do="undo" data-hot="Z">Undo</button>
    <span class="field wish last"><input name="wish" maxlength="500" aria-label="What you want"
placeholder="What you want, or nothing" data-hot="W" aria-keyshortcuts="W"><kbd>W</kbd></span>
    <button type="button" data-do="one" data-hot="P">Plan This Ticket</button>
    <button type="button" data-do="all" data-hot="Shift+P">Plan All Tickets</button>
    <button type="button" data-do="make" data-hot="Shift+M">Make Tickets</button></div>
    <div class="news" hidden></div><div class="work"><div id="planning-canvas"></div><form autocomplete="off">
    <h3></h3><div class="suggested" hidden></div>
    <label data-for="plan">Plan Name <input name="name" maxlength="80"></label>
    <p data-for="plan" class="help">Click a ticket to change it. Drag the blue dot on its right side to a ticket that
waits for it.</p>
    <p data-for="made" class="fixed"></p>
    <label data-for="box">Title <input name="title" maxlength="120"></label>
    <label data-for="box">Repo <select name="repo"></select></label>
    <label data-for="box">Description <textarea name="text" rows="5" maxlength="20000"
      placeholder="What to change, and why"></textarea></label>
    <label data-for="box">Acceptance Criteria <textarea name="done" rows="4" maxlength="20000"
      placeholder="One thing to check on each line"></textarea></label>
    <label data-for="box">Waits For <select name="before"></select></label><div class="befores" data-for="box"></div>
    <div class="calls"><button type="button" data-for="box" data-do="remove">Remove Ticket</button>
    <button type="button" data-for="plan" data-do="delete" data-hot="Shift+D">Delete Plan</button></div></form></div>
    </div>`);
  const drawing = page.querySelector(".drawing"), form = page.querySelector("form"), {elements} = form;
  const host = page.querySelector("#planning-canvas"), news = page.querySelector(".news");
  const hints = page.querySelector(".suggested"), wish = page.querySelector("[name=wish]"), buttons = {};
  const marked = new Set();
  for (const button of page.querySelectorAll("[data-do]")) {
    buttons[button.dataset.do] = button;
    if (button.dataset.hot) addHot(button, button.dataset.hot);
  }
  const FIELDS = ["title", "repo", "text", "done"], SAVE_MS = 600, DEEPEST = 100;
  let plans = [], repos = [], plan = null, chosen = "", from = "", arrow = "", changed = false;
  let saving = null, timer = 0;
  let past = [], typing = "", dropped = new Set();

  const boxOf = (id) => plan?.boxes.find((one) => one.id === id);
  const toPlan = () => (marked.size ? [...marked] : [chosen]).filter((id) => boxOf(id) && !boxOf(id).ticket);
  const suggestions = () => (plan?.explored?.tickets ?? []).filter((one) => {
    const box = boxOf(one.id);
    if (dropped.has(one.id) || box?.ticket) return false;
    return one.new ? !box : box && FIELDS.some((name) => box[name] !== one[name]);
  });
  const suggested = (id) => suggestions().find((one) => one.id === id);
  const has = ([first, then]) => plan.links.some(([a, b]) => a === first && b === then);
  const missingLinks = () => (plan?.explored?.links ?? []).filter((one) => !has(one) && !dropped.has(one.join(" ")));

  /* Where the missing tickets an agent suggests are drawn: under everything else. */
  function newBoxes() {
    const low = Math.max(0, ...plan.boxes.map((one) => one.y + BOX.high + 40));
    return suggestions().filter((one) => one.new).map((one, n) => ({...one, x: 40 + n * (BOX.wide + 40), y: low}));
  }

  const canvas = planCanvas(host, (box) => ({
    hint: box.new,
    kind: box.ticket ? "merge" : suggested(box.id) ? "reviewing" : "",
    note: box.ticket ?? (suggested(box.id) ? "Suggestion" : FIELDS.every((name) => box[name]) ? "" : "Unfinished"),
  }), {
    pick(id, more) {
      arrow = "";
      if (from && id && id !== from) return connect(from, id);
      if (more && id) return mark(id);
      marked.clear();
      chosen = id;
      from = "";
      draw();
    },
    pickLink(name) { arrow = name; chosen = from = ""; marked.clear(); draw(); },
    link: connect,
    unlink(first, then) {
      const last = boxOf(then);
      if (last?.ticket) return say(top, `${last.ticket} already exists, so what it waits for can't change.`);
      change(() => { plan.links = plan.links.filter(([a, b]) => a !== first || b !== then); });
      arrow = "";
      draw();
    },
    move(id, x, y, ended) {
      const box = boxOf(id);
      if (!box) return;
      if (ended) {
        chosen = id;
        return touch();
      }
      if (typing !== `move ${id}`) remember(`move ${id}`);
      Object.assign(box, {x, y});
      canvas.draw();
    },
  });

  /* Put a ticket among the ones to plan together, or take it out. */
  function mark(id) {
    if (!marked.size && chosen && chosen !== id) marked.add(chosen);
    if (!marked.delete(id)) marked.add(id);
    chosen = marked.has(id) ? id : [...marked].at(-1) ?? "";
    from = arrow = "";
    draw();
  }

  async function ask(only) {
    if (!await save()) return;
    await call(top, "", `plan ${JSON.stringify({do: "explore", id: plan.id, only, say: wish.value})}`);
  }

  function connect(first, then) {
    const last = boxOf(then);
    from = "";
    chosen = then;
    if (!boxOf(first) || !last || first === then || has([first, then])) return draw();
    if (last.ticket) say(top, `${last.ticket} already exists, so what it waits for can't change.`);
    else if (loops(plan.links, first, then)) say(top, "That arrow would make these tickets wait for each other.");
    else change(() => plan.links.push([first, then]));
    draw();
  }

  function remember(what) {
    if (what && what === typing) return;
    typing = what;
    past.push(JSON.stringify({name: plan.name, boxes: plan.boxes, links: plan.links}));
    if (past.length > DEEPEST) past.shift();
  }

  function touch() {
    changed = true;
    if (!typing.startsWith("field ")) typing = "";
    clearTimeout(timer);
    timer = setTimeout(save, SAVE_MS);
    draw();
  }

  function change(how, what = "") {
    remember(what);
    how();
    touch();
  }

  async function send(request) {
    try {
      const body = new URLSearchParams({line: `plan ${JSON.stringify(request)}`});
      const reply = await fetch("", {method: "POST", body});
      return [reply.ok, await reply.text()];
    } catch {
      return [false, "Not saved. The board has stopped."];
    }
  }

  async function save() {
    clearTimeout(timer);
    while (saving) await saving;
    if (!changed || !plan) return true;
    const mine = plan, {id, name, seen, boxes, links} = mine;
    changed = false;
    say(top, "Saving...");
    saving = send({do: "save", id, name, seen, boxes, links});
    const [ok, said] = await saving;
    saving = null;
    if (ok) mine.seen = Number(said);
    else changed = true;
    say(top, ok ? "Saved" : said, ok);
    return ok;
  }

  function fill(field, value) {
    if (document.activeElement !== field && field.value !== value) field.value = value;
  }

  function options(field, wanted) {
    const now = [...field.options].map((one) => `${one.value} ${one.textContent}`).join("\\n");
    if (now === wanted.map(([value, text]) => `${value} ${text}`).join("\\n")) return;
    const picked = field.value;
    field.replaceChildren(...wanted.map(([value, text]) => new Option(text, value)));
    field.value = picked;
  }

  function drawForm() {
    const extra = newBoxes().find((one) => one.id === chosen), box = boxOf(chosen), hint = suggested(chosen);
    const made = box?.ticket;
    set(form.querySelector("h3"), "textContent",
      extra ? "Suggested Ticket" : made ? box.ticket : box ? "Ticket" : "This Plan");
    for (const part of form.querySelectorAll("[data-for]")) {
      part.hidden = part.dataset.for !== (extra ? "" : made ? "made" : box ? "box" : "plan");
    }
    fill(elements.name, plan.name);
    options(elements.repo, [["", "The Agent Decides"], ...repos.map((name) => [name, name])]);
    if (box) for (const name of FIELDS) fill(elements[name], box[name]);
    if (made) form.querySelector(".fixed").textContent = `${box.title}\\n\\n${box.text}\\n\\n${box.done}`;
    if (box) {
      const before = plan.links.filter(([, then]) => then === chosen).map(([first]) => first);
      const free = plan.boxes.filter((one) => one.id !== chosen && !before.includes(one.id)
        && !loops(plan.links, one.id, chosen));
      options(elements.before, [["", free.length ? "Add One" : "None Left to Add"],
        ...free.map((one) => [one.id, one.title || "Untitled Ticket"])]);
      form.querySelector(".befores").replaceChildren(...before.map((first) => {
        const name = boxOf(first).title || "Untitled Ticket";
        const button = make("button", {type: "button", textContent: `${name} \\u00d7`, title: "Don't wait for it"});
        button.addEventListener("click", () => change(() => {
          plan.links = plan.links.filter(([a, b]) => a !== first || b !== chosen);
        }));
        return button;
      }));
    }
    hints.hidden = !hint;
    if (!hint || hints.dataset.of === `${chosen} ${plan.explored.at} ${plan.seen}`) return;
    hints.dataset.of = `${chosen} ${plan.explored.at} ${plan.seen}`;
    const names = {title: "Title", repo: "Repo", text: "Description", done: "Acceptance Criteria"};
    const list = make("dl");
    for (const name of FIELDS) {
      if (hint[name] && hint[name] !== box?.[name]) {
        list.append(make("dt", {textContent: names[name]}), make("dd", {textContent: hint[name]}));
      }
    }
    const use = make("button", {type: "button", textContent: hint.new ? "Add It" : "Use This"});
    const leave = make("button", {type: "button", textContent: "Leave It"});
    addHot(use, "Y");
    use.addEventListener("click", () => take([hint]));
    leave.addEventListener("click", () => { dropped.add(hint.id); if (hint.new) chosen = ""; draw(); });
    hints.replaceChildren(make("h4", {textContent: "An Agent Suggests"}), make("p", {textContent: hint.why}), list,
      make("div", {className: "calls"}, use, leave));
  }

  function drawNews() {
    const {asked, error, running, questions = []} = plan.explored ?? {}, many = suggestions().length;
    const arrows = missingLinks().length, parts = [];
    news.classList.toggle("problem", Boolean(error));
    if (asked) {
      const stop = make("button", {type: "button", textContent: "Stop"});
      addHot(stop, "Shift+S");
      stop.addEventListener("click", () => call(top, "", `plan ${JSON.stringify({do: "stop", id: plan.id})}`));
      parts.push(running ? "An agent is reading the code. You can keep drawing."
        : "An agent will read the code when one is free. You can keep drawing.", make("div", {}, stop));
    } else if (error) {
      parts.push(`The agent couldn't read the code: ${error}`);
    } else if (plan.explored?.at) {
      const counts = [many && `${many} ${many === 1 ? "ticket" : "tickets"}`, arrows && `${arrows} new `
        + (arrows === 1 ? "arrow" : "arrows")].filter(Boolean).join(" and ");
      parts.push(counts ? `The agent read the code. It suggests changes: ${counts}.`
        : "The agent read the code. No suggestions are left.");
      if (questions.length) parts.push(make("ul", {}, ...questions.map((one) => make("li", {textContent: one}))));
    }
    news.hidden = !parts.length;
    const state = JSON.stringify([asked, running, error, many, arrows, plan.explored?.at, plan.id]);
    if (news.dataset.state === state) return;
    news.dataset.state = state;
    if (!asked && plan.explored?.at) {
      const all = make("button", {type: "button", textContent: "Use All"});
      const drop = make("button", {type: "button", textContent: "Clear"});
      addHot(all, "Shift+Y");
      addHot(drop, "K");
      all.hidden = !many && !arrows;
      all.addEventListener("click", () => take(suggestions(), missingLinks()));
      drop.addEventListener("click", async () => {
        await call(top, "", `plan ${JSON.stringify({do: "forget", id: plan.id})}`);
      });
      parts.push(make("div", {}, all, drop));
    }
    news.replaceChildren(...parts);
  }

  /* Take what an agent suggests: for one ticket, with its arrows from tickets that are in the plan. */
  function take(some, links = null) {
    if (drawing.inert) return;
    const places = new Map(newBoxes().map((one) => [one.id, one]));
    change(() => {
      for (const {id, title, repo, text, done} of some) {
        const box = boxOf(id), given = {title, repo, text, done};
        if (box) Object.assign(box, given);
        else plan.boxes.push({id, ...given, x: places.get(id).x, y: places.get(id).y});
      }
      const mine = new Set(some.map((one) => one.id));
      for (const [first, then] of links ?? missingLinks().filter((one) => one.some((id) => mine.has(id)))) {
        if (boxOf(first) && boxOf(then) && !loops(plan.links, first, then)) plan.links.push([first, then]);
      }
    });
  }

  function draw() {
    page.querySelector(".none").hidden = Boolean(plan);
    drawing.hidden = !plan;
    options(picker, plans.map((one) => [one.id, one.id === plan?.id ? plan.name : one.name]));
    picker.parentElement.hidden = !plans.length;
    if (!plan) return;
    picker.value = plan.id;
    const boxes = [...plan.boxes, ...newBoxes()], ids = new Set(boxes.map((one) => one.id));
    if (!ids.has(chosen)) chosen = "";
    if (!ids.has(from)) from = "";
    buttons.undo.disabled = !past.length;
    set(buttons.link, "textContent", from ? "Pick the Waiting Ticket" : "Connect");
    buttons.make.disabled = !plan.boxes.length || plan.boxes.every((one) => one.ready);
    for (const id of marked) if (!boxOf(id)) marked.delete(id);
    const some = toPlan();
    set(buttons.one, "textContent", some.length > 1 ? "Plan These Tickets" : "Plan This Ticket");
    buttons.one.disabled = Boolean(plan.explored?.asked) || !some.length;
    buttons.all.disabled = Boolean(plan.explored?.asked) || plan.boxes.every((one) => one.ticket);
    const hinted = missingLinks().filter((one) => one.every((id) => ids.has(id)));
    canvas.draw({boxes, links: plan.links, hints: hinted, chosen, from, link: arrow, marked});
    drawForm();
    drawNews();
  }

  function open(id) {
    plan = structuredClone(plans.find((one) => one.id === id) ?? plans.at(-1) ?? null);
    past = [];
    dropped = new Set();
    chosen = from = arrow = typing = wish.value = "";
    marked.clear();
    if (plan) localStorage.setItem("plan", plan.id);
    draw();
  }

  new MutationObserver(() => {
    const given = JSON.parse(found.firstElementChild?.dataset.plans ?? '{"plans": [], "repos": []}');
    ({plans, repos} = given);
    const mine = plans.find((one) => one.id === plan?.id);
    if (!mine) return open(localStorage.getItem("plan"));
    if (plan.explored?.at !== mine.explored.at) {
      const {only = []} = mine.explored;
      dropped = new Set([...dropped].filter((name) => only.length && !name.split(" ").some((id) => only.includes(id))));
    }
    plan.explored = mine.explored;
    if (!changed && !saving && mine.seen > plan.seen) plan = structuredClone(mine);
    draw();
  }).observe(found, {childList: true});

  function add() {
    const id = Math.random().toString(36).slice(2, 10), step = BOX.high + 30;
    let x = Math.round((host.scrollLeft + 40) / STEP) * STEP, y = Math.round((host.scrollTop + 40) / STEP) * STEP;
    while (plan.boxes.some((one) => Math.abs(one.x - x) < BOX.wide && Math.abs(one.y - y) < BOX.high)) y += step;
    const last = boxOf(chosen);
    change(() => plan.boxes.push({id, title: "", text: "", done: "", repo: last?.repo ?? plan.boxes.at(-1)?.repo
      ?? (repos.length === 1 ? repos[0] : ""), x, y}));
    chosen = id;
    draw();
    canvas.show(id);
    elements.title.focus();
  }

  function removeBox() {
    if (!boxOf(chosen) || boxOf(chosen).ticket) return;
    change(() => {
      plan.boxes = plan.boxes.filter((one) => one.id !== chosen);
      plan.links = plan.links.filter((one) => !one.includes(chosen));
    });
    say(top, "Removed. Undo brings it back.", true);
  }

  const DOES = {
    add,
    remove: removeBox,
    async new() {
      if (!await save()) return;
      const [ok, said] = await send({do: "new", name: `Plan ${plans.length + 1}`});
      if (!ok) return say(top, said);
      await loadTables();
      open(said);
      elements.name.focus();
      elements.name.select();
    },
    link() {
      if (from) from = "";
      else if (boxOf(chosen)) from = chosen;
      else return say(top, "Select the ticket that comes first, then press Connect.");
      draw();
    },
    tidy() {
      const placed = tidy(plan.boxes, plan.links);
      change(() => { for (const box of plan.boxes) Object.assign(box, placed.get(box.id)); });
      host.scrollTo(0, 0);
    },
    undo() {
      if (!past.length) return;
      const made = new Map(plan.boxes.filter((one) => one.ticket).map((one) => [one.id, one]));
      const {name, boxes, links} = JSON.parse(past.pop());
      Object.assign(plan, {name, links, boxes: boxes.map((one) => made.get(one.id) ?? one)});
      typing = "";
      touch();
    },
    one: () => ask(toPlan()),
    all: () => ask([]),
    async make() {
      if (!sure(buttons.make, "Make Tickets") || !await save()) return;
      drawing.inert = true;
      await call(top, "", `plan ${JSON.stringify({do: "make", id: plan.id})}`);
      drawing.inert = false;
      past = [];
      draw();
    },
    async delete() {
      if (!sure(buttons.delete, "Delete")) return;
      const id = plan.id;
      changed = false;
      if (await call(top, "", `plan ${JSON.stringify({do: "delete", id})}`)) open("");
    },
  };
  page.addEventListener("click", (event) => {
    const what = event.target.closest("[data-do]")?.dataset.do;
    if (what) once(page, async () => DOES[what]());
  });
  wish.addEventListener("keydown", (event) => {
    if (event.key !== "Enter" || event.isComposing) return;
    event.preventDefault();
    buttons[toPlan().length ? "one" : "all"].click();
  });
  form.addEventListener("submit", (event) => event.preventDefault());
  form.addEventListener("input", ({target}) => {
    const box = boxOf(chosen);
    if (target === elements.name) change(() => { plan.name = target.value; }, "field name");
    else if (target === elements.before) {
      const first = target.value;
      target.value = "";
      if (first) change(() => plan.links.push([first, chosen]));
    } else if (box) change(() => { box[target.name] = target.value; }, `field ${chosen} ${target.name}`);
  });
  form.addEventListener("focusout", () => { typing = ""; });
  picker.addEventListener("input", async () => {
    const wanted = picker.value;
    if (await save()) open(wanted);
    else draw();
  });
  window.addEventListener("pagehide", save);

  const table = tables.find((one) => one.page === page);
  table.onKey = (event) => {
    if (!plan || drawing.inert) return false;
    const {key} = event;
    if (key in ARROWS) {
      const [across, down] = ARROWS[key], box = boxOf(chosen);
      if (event.shiftKey && box && !from) {
        change(() => Object.assign(box, {x: Math.max(0, box.x + across * 2 * STEP), y: Math.max(0, box.y + down * 2
          * STEP)}), `nudge ${chosen}`);
      } else {
        chosen = canvas.near(chosen, across, down);
        arrow = "";
      }
      draw();
      canvas.show(chosen);
    } else if (key === " " && boxOf(chosen) && !event.target.closest(".tools, form, .news, .bar")) {
      mark(chosen);
    } else if (key === "Enter" && from && chosen !== from) {
      connect(from, chosen);
    } else if (key === "Enter" && !event.target.closest(".tools, form, .news, .bar") && boxOf(chosen)) {
      elements.title.focus();
    } else if ((key === "Delete" || key === "Backspace") && (chosen || arrow)) {
      if (arrow) host.querySelector(".plan-cut").click();
      else removeBox();
    } else {
      return false;
    }
    event.preventDefault();
    return true;
  };
  table.unselect = () => {
    const {activeElement} = document;
    if (activeElement === wish || form.contains(activeElement)) return activeElement.blur();
    if (!from) chosen = "";
    marked.clear();
    from = arrow = "";
    draw();
  };
}
""",
    keys={
        "planning": {
            "Arrow keys": "Move between the tickets. With Shift, move the ticket",
            "Enter": "Change the selected ticket",
            "Escape": "Leave a text box, then unselect",
            "Delete": "Remove the selected ticket or arrow",
            "N, L": "New Plan, or go to the Plan drop-down",
            "A": "Add Ticket",
            "C": "Connect the selected ticket to one that waits for it, picked with the arrow keys and Enter",
            "T, Z": "Tidy Up, or Undo",
            "Space": "Mark the ticket, to plan several. Shift and click does the same",
            "P, Shift+P": "Plan This Ticket, or Plan All Tickets: an agent reads the code and suggests better ones",
            "W": "Say what you want from the agent. Enter sends it",
            "Shift+S": "Stop the agent",
            "Y, Shift+Y, K": "Use This, Use All, or Clear, for what the agent suggests",
            "Shift+M": "Make Tickets. Press it twice",
            "Shift+D": "Delete Plan, while no ticket is selected. Press it twice",
        }
    },
)
