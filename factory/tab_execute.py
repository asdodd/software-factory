"""The Execute Plan page: start a plan's tickets and follow how far each one is."""

import json
import time
from html import escape

from factory import plans, sample_plans, states
from factory.board_tab import PLANNING, Source, Step, Tab, Task
from factory.plan_canvas import SCRIPT, STYLE


def _day(at: float) -> str:
    moment = time.localtime(at)
    return f"{time.strftime('%B', moment)} {moment.tm_mday}, {moment.tm_year}"


def view(source: Source, now: float) -> str:
    listed = []
    for plan in plans.every(source.control):
        found = plans.progress(source.state, plan)
        boxes = [{**box, **found[box["id"]]} for box in sorted(plan["boxes"], key=lambda one: (one["x"], one["y"]))]
        at = plans.done_at(source.state, plan)
        day = _day(plan.get("finished", at)) if at is not None else ""
        listed.append({**plan, "boxes": boxes, "going": plan.get("going", False), "finished": day})
    listed = listed or [sample_plans.drafted(), sample_plans.started()]
    return f'<div data-plans="{escape(json.dumps(listed))}"></div>'


TAB = Tab(
    group=PLANNING,
    place=20,
    name="execute",
    title="Execute Plan",
    icon=(
        '<circle cx="5" cy="12" r="2.5"/><circle cx="13" cy="5.5" r="2.5"/><circle cx="13" cy="18.5" r="2.5"/>'
        '<path d="M7 10.5l4-3.5M7 13.5l4 3.5M18 9l4 3-4 3z"/>'
    ),
    view=view,
    bar="""<span class="field when"><select aria-label="Plan" data-hot="L" aria-keyshortcuts="L" name="plan"></select>
<kbd>L</kbd></span><button type="button" data-go data-hot="Shift+S">Start Plan</button>""",
    style=STYLE + """
.tab#execute .far { margin: 0 0 10px; }
.tab#execute .far div { display: flex; gap: 2px; height: 10px; overflow: hidden; border-radius: 5px; }
.tab#execute .far i { flex: 1; background: var(--kind, var(--line)); }
.tab#execute .far p { margin: 6px 0 0; color: var(--dim); font-size: 13px; }
.tab#execute .work { display: grid; grid-template-columns: minmax(0, 1fr) 300px; gap: 14px; align-items: start; }
.tab#execute aside { display: grid; gap: 8px; padding: 14px; background: var(--card); border: 1px solid var(--line);
  border-radius: 6px; overflow-wrap: anywhere; }
.tab#execute aside h3 { margin: 0; font-size: 15px; }
.tab#execute aside :is(.state, .note, .repo, .text) { margin: 0; font-size: 13px; }
.tab#execute aside .text { min-width: 0; }
.tab#execute aside .dim { color: var(--dim); }
.tab#execute aside button { margin: 0; justify-self: start; }
.tab#execute .state { color: var(--kind, var(--dim)); font-weight: 600; }
.tab#execute .plan-box[data-kind=merged] { border-color: var(--merged); border-left-color: var(--merged);
  background: color-mix(in srgb, var(--merged) 16%, var(--bg)); }
.tab#execute .plan-box[data-kind=waits] { border-style: dashed; border-left-style: solid; }
.tab#execute .plan-box b { flex: 0 1 auto; min-height: 17px; }
.tab#execute .plan-box span { flex: none; flex-wrap: wrap; white-space: normal; row-gap: 0; }
.tab#execute .plan-box span em { overflow: visible; overflow-wrap: anywhere; line-height: 1.3; }
.tab#execute .states { display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap: 8px 16px;
  margin: 0 0 10px; }
.tab#execute .states h4 { display: flex; align-items: center; margin: 0 0 3px; font-size: 13px; }
.tab#execute .states .legend { margin: 0; }
@media (max-width: 900px) {
  .tab#execute .work { grid-template-columns: minmax(0, 1fr); }
  .tab#execute .plan-canvas { height: 60vh; }
}
""",
    script="""
{
"""
    + SCRIPT
    + """
  const page = document.querySelector("#execute"), found = page.querySelector(".found");
  const top = page.querySelector(".bar");
  const picker = page.querySelector("[name=plan]"), go = page.querySelector("[data-go]");
  found.hidden = true;
  page.insertAdjacentHTML("beforeend", `"""
    + sample_plans.note("Make your own on Plan Work.")
    + """<div class="drawing" hidden><div class="far"><div aria-hidden="true"></div><p></p></div>
    """
    + states.legend()
    + """<div class="work">
    <div id="execute-canvas"></div><aside><h3></h3><p class="state"></p><p class="note"></p><p class="dim repo"></p>
    <div class="text"></div><a target="_blank" rel="noreferrer"></a>
    <button type="button" data-context data-hot="F">Full Context</button></aside></div></div>`);
  addHot(go, "Shift+S");
  const part = (name) => page.querySelector(name), host = part("#execute-canvas"), full = part("[data-context]");
  addHot(full, "F");
  let plans = [], plan = null, chosen = "";

  /* While a ticket has a card, the card says which column it is in, and which state unless its work has ended. */
  const how = (box) => {
    const card = box.ticket && cards.get(box.ticket)?.node;
    const column = card && [...columns].find(([, one]) => one.list.contains(card))?.[0];
    const carded = card && box.state === "working";
    const kind = carded ? card.dataset.kind : box.state;
    const says = carded ? card.querySelector(".tag")?.textContent || box.says
      : legend.get(kind)?.label ?? box.says;
    return {kind, says, column: column ?? legend.get(kind)?.column};
  };
  const legend = new Map([...page.querySelectorAll(".states > div")].flatMap((group) =>
    [...group.querySelectorAll("[data-kind]")].map((one) =>
      [one.dataset.kind, {label: one.textContent, column: group.dataset.column}])));
  /* The box names one ticket it waits for, or how many. The rest is on hover and at the side. */
  const short = (box) => {
    const {kind, says, column} = how(box), waits = box.waits?.split(", ") ?? [];
    const named = waits.length > 1 ? `Waits for ${waits.length} tickets` : waits.length ? `Waits for ${waits[0]}` : "";
    const note = kind === "waits" && named ? named : says;
    return {kind, column, note, title: box.waits ? `${says}. Waits for ${box.waits}` : says};
  };
  const canvas = planCanvas(host, (box) => ({
    ...short(box), more: box.ticket ?? box.repo, done: box.state === "merged",
  }));

  function draw() {
    part(".sample").hidden = !plan?.sample;
    part(".drawing").hidden = !plan;
    picker.parentElement.hidden = go.hidden = !plan;
    if (!plan) return;
    const names = plans.map((one) => one.name).join("\\n");
    if (names !== [...picker.options].map((one) => one.textContent).join("\\n")) {
      picker.replaceChildren(...plans.map((one) => new Option(one.name, one.id)));
    }
    picker.value = plan.id;
    const {boxes, links, going, finished} = plan, merged = boxes.filter((one) => one.state === "merged").length;
    const left = boxes.filter((one) => !["merged", "closed"].includes(one.state));
    if (!go.textContent.startsWith(SURE)) set(go, "textContent", going ? "Pause Plan" : "Start Plan");
    go.disabled = !going && !left.some((one) => one.ticket);
    go.hidden = Boolean(finished || plan.sample);
    part(".far div").replaceChildren(...boxes.map((one) => {
      const bar = make("i");
      bar.dataset.kind = how(one).kind;
      return bar;
    }));
    const counts = new Map();
    for (const box of left) counts.set(how(box).says, (counts.get(how(box).says) ?? 0) + 1);
    set(part(".far p"), "textContent", [...(finished ? [`Finished ${finished}`] : []),
      `${merged} of ${boxes.length} merged`, ...[...counts].map(([name, many]) => `${name}: ${many}`)]
      .join(" \\u00b7 "));
    if (!boxes.some((one) => one.id === chosen)) chosen = "";
    canvas.draw({boxes, links, chosen});
    const box = boxes.find((one) => one.id === chosen), card = cards.get(box?.ticket)?.node, link = part("aside a");
    set(part("aside h3"), "textContent", box ? box.title || "Untitled Ticket" : plan.name);
    const whole = finished ? `Finished ${finished}` : going ? "Running" : "Not Running";
    set(part("aside .state"), "textContent", box ? short(box).title : whole);
    if (box) part("aside .state").dataset.kind = how(box).kind;
    else delete part("aside .state").dataset.kind;
    const note = box ? card?.querySelector(".body p:not(.tag):not(.plan)")?.textContent ?? ""
      : finished ? "Every ticket is merged or closed. Add a ticket on Plan Work to open it again." : going
      ? "A ticket starts by itself when the ones it waits for are merged and there is room. You do the merging."
      : "Press Start Plan to let tickets start by themselves, each after the ones it waits for. You do the merging.";
    if (part("aside .note").dataset.mdInline !== note) part("aside .note").dataset.mdInline = note;
    set(part("aside .repo"), "textContent", box?.repo ?? "");
    const text = box ? [box.text, box.done].filter(Boolean).join("\\n\\n") : "";
    if (part("aside .text").dataset.md !== text) part("aside .text").dataset.md = text;
    link.hidden = !box?.url;
    if (box?.url) Object.assign(link, {href: box.url, textContent: box.ticket});
    full.hidden = plan.sample || box?.state !== "working";
  }

  function open(id) {
    plan = plans.find((one) => one.id === id) ?? plans.at(-1) ?? null;
    if (plan && !plan.sample) localStorage.setItem("plan", plan.id);
    draw();
  }

  new MutationObserver(() => {
    plans = JSON.parse(found.firstElementChild?.dataset.plans ?? "[]");
    open(plan?.id ?? localStorage.getItem("plan"));
  }).observe(found, {childList: true});
  new MutationObserver(() => { if (!page.hidden) draw(); }).observe(main, {subtree: true, childList: true,
    attributes: true, attributeFilter: ["data-kind"]});
  window.addEventListener("hashchange", () => {
    if (location.hash === "#execute" && plan) open(localStorage.getItem("plan"));
  });
  picker.addEventListener("input", () => { chosen = ""; open(picker.value); });
  document.addEventListener("click", (event) => {
    const link = event.target.closest("a[data-plan]");
    if (!link) return;
    localStorage.setItem("plan", link.dataset.plan);
    chosen = "";
    if (location.hash === "#execute") open(link.dataset.plan);
  }, true);
  host.addEventListener("pick", ({detail}) => { chosen = detail; draw(); });
  host.addEventListener("click", (event) => { if (!event.target.closest(".plan-box")) { chosen = ""; draw(); } });
  full.addEventListener("click", () => openContext(plan.boxes.find((one) => one.id === chosen).ticket));
  go.addEventListener("click", () => {
    const what = plan.going ? "pause" : "start";
    if (what === "start" && !sure(go, "Start Plan")) return;
    once(page, () => call(top, "", `plan ${JSON.stringify({do: what, id: plan.id})}`));
  });

  const table = tables.find((one) => one.page === page);
  table.onKey = (event) => {
    if (!plan || !(event.key in ARROWS)) return false;
    const next = canvas.near(chosen, ...ARROWS[event.key]);
    if (event.key === "ArrowLeft" && (!chosen || next === chosen)) return false;
    event.preventDefault();
    chosen = next;
    draw();
    canvas.show(chosen);
    return true;
  };
  table.unselect = () => { chosen = ""; draw(); };
}
""",
    keys={
        "execute": {
            "Arrow keys": "Moves between tickets",
            "Escape": "Unselects the ticket",
            "L": "Goes to Plan",
            "F": "Shows the full context",
            "Shift+S": "Starts or pauses the plan. Press Start twice",
        }
    },
    tour=(
        Step(
            "execute",
            "Execute Plan",
            "Each ticket has the color and the sign of its state, as on the Dashboard. Start Plan claims "
            "a ticket once the ones it waits for are merged.",
        ),
    ),
    deeper=(
        Step(
            "execute",
            "Following a Plan",
            "Start Plan claims the tickets as the ones they wait for are merged.",
            at="#execute [data-go]",
            task=Task(
                "Click a ticket's box to see where it is.",
                "#execute .plan-box",
            ),
        ),
    ),
)
