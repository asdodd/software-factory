"""The open space a plan is drawn in: tickets as boxes, and an arrow from each to the ones that wait for it.

Plan Work can change it, and Execute Plan only shows it. Both take SCRIPT into their own.
"""

STYLE = """
.plan-canvas { position: relative; height: max(420px, calc(100vh - 230px)); overflow: auto; background: var(--card)
  radial-gradient(var(--line) 1px, transparent 1px) 0 0 / 20px 20px; border: 1px solid var(--line); border-radius: 6px;
  user-select: none; }
.plan-canvas:focus-visible { outline: 2px solid var(--blue); }
.plan-space { position: relative; min-width: 100%; min-height: 100%; }
.plan-space svg { position: absolute; inset: 0; width: 100%; height: 100%; pointer-events: none; }
.plan-space path { fill: none; stroke: var(--dim); stroke-width: 2; }
.plan-space path.hit { stroke: transparent; stroke-width: 18; pointer-events: stroke; cursor: pointer; }
.plan-space path.done { stroke: var(--green); }
.plan-space path.chosen { stroke: var(--blue); stroke-width: 3; }
.plan-space path.hint { stroke: var(--purple); stroke-dasharray: 6 5; }
.plan-space marker path { fill: var(--dim); stroke: none; }
.plan-space button.plan-box { position: absolute; display: flex; flex-direction: column; gap: 3px; width: 220px;
  height: 88px; margin: 0; padding: 9px 12px; text-align: left; white-space: normal; color: var(--ink);
  background: var(--bg); border: 1px solid var(--line); border-left: 4px solid var(--kind, var(--dim));
  border-radius: 6px; font-size: 14px; cursor: pointer; }
.plan-can-edit button.plan-box { cursor: grab; touch-action: none; }
.plan-box b { display: -webkit-box; overflow: hidden; font-weight: 600; line-height: 1.25; -webkit-line-clamp: 2;
  -webkit-box-orient: vertical; overflow-wrap: anywhere; }
.plan-box span { display: flex; justify-content: space-between; gap: 8px; margin-top: auto; color: var(--dim);
  font-size: 12px; white-space: nowrap; }
.plan-box span em { overflow: hidden; font-style: normal; text-overflow: ellipsis; }
.plan-box span em + em { color: var(--kind, var(--dim)); font-weight: 600; }
.plan-space button.plan-box.chosen { outline: 2px solid var(--blue); outline-offset: 1px; }
.plan-space button.plan-box.marked { outline: 2px solid var(--blue); outline-offset: 1px;
  background: color-mix(in srgb, var(--blue) 18%, var(--bg)); }
.plan-space button.plan-box.from { outline: 2px dashed var(--blue); outline-offset: 3px; }
.plan-space button.plan-box.hint { border-style: dashed; border-color: var(--purple); }
.plan-box i { position: absolute; top: 50%; right: -9px; width: 16px; height: 16px; translate: 0 -50%;
  cursor: crosshair; background: var(--blue); border: 3px solid var(--bg); border-radius: 50%; opacity: 0;
  touch-action: none; }
.plan-box:hover i, .plan-box.chosen i { opacity: 1; }
.plan-space button.plan-cut { position: absolute; margin: 0; padding: 2px 9px; translate: -50% -50%; font-size: 13px; }
"""

SCRIPT = """
  const BOX = {wide: 220, high: 88}, STEP = 10;
  const loops = (links, from, to) => {
    const seen = new Set(), left = [to];
    while (left.length) {
      const one = left.pop();
      if (one === from) return true;
      if (seen.has(one)) continue;
      seen.add(one);
      left.push(...links.filter(([first]) => first === one).map(([, then]) => then));
    }
    return false;
  };

  /* Draws a plan in `host`. `looks(box)` gives {kind, note, more}, and `acts` what a person's moves do. */
  function planCanvas(host, looks, acts = null) {
    const space = make("div", {className: "plan-space"}), svgNS = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(svgNS, "svg"), nodes = new Map();
    const cut = make("button", {type: "button", className: "plan-cut", textContent: "Remove Arrow", hidden: true});
    svg.innerHTML = `<defs><marker id="${host.id}-tip" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="8"
      markerHeight="8" markerUnits="userSpaceOnUse" orient="auto"><path d="M0 0L8 4L0 8z"/></marker></defs><g></g>`;
    host.classList.add("plan-canvas");
    host.classList.toggle("plan-can-edit", Boolean(acts));
    host.tabIndex = -1;
    space.append(svg, cut);
    host.append(space);
    let shown = {boxes: [], links: [], hints: [], chosen: "", from: "", link: ""}, held = null;

    const at = (event) => {
      const {left, top} = space.getBoundingClientRect();
      return {x: event.clientX - left, y: event.clientY - top};
    };
    const curve = (a, b) => {
      const bend = Math.max(36, Math.abs(b.x - a.x) / 2);
      return `M${a.x} ${a.y}C${a.x + bend} ${a.y} ${b.x - bend} ${b.y} ${b.x} ${b.y}`;
    };
    const line = (d, name, more = "") => `<path d="${d}" class="${name}" marker-end="url(#${host.id}-tip)"${more}/>`;

    function drawLinks() {
      const boxes = new Map(shown.boxes.map((one) => [one.id, one]));
      const out = (one) => ({x: one.x + BOX.wide, y: one.y + BOX.high / 2});
      const into = (one) => ({x: one.x - 2, y: one.y + BOX.high / 2});
      let drawn = "";
      cut.hidden = true;
      for (const [kind, links] of [["", shown.links], ["hint", shown.hints]]) {
        for (const [first, then] of links) {
          const a = boxes.get(first), b = boxes.get(then), name = `${first} ${then}`;
          if (!a || !b) continue;
          const from = out(a), to = into(b), d = curve(from, to), chosen = !kind && shown.link === name;
          drawn += line(d, `${kind} ${chosen ? "chosen" : ""} ${looks(a).done ? "done" : ""}`);
          if (acts && !kind) drawn += `<path class="hit" d="${d}" data-link="${name}"/>`;
          if (!chosen) continue;
          cut.hidden = false;
          Object.assign(cut.style, {left: `${(from.x + to.x) / 2}px`, top: `${(from.y + to.y) / 2}px`});
        }
      }
      if (held?.link) drawn += line(curve(out(boxes.get(held.link)), held.now), "chosen");
      svg.querySelector("g").innerHTML = drawn;
    }

    function draw(next = {}) {
      shown = {...shown, ...next};
      const ids = new Set(shown.boxes.map((one) => one.id));
      for (const [id, node] of nodes) if (!ids.has(id)) { node.remove(); nodes.delete(id); }
      let right = 0, low = 0;
      for (const box of shown.boxes) {
        let node = nodes.get(box.id);
        if (!node) {
          node = make("button", {type: "button", className: "plan-box"}, make("b"),
            make("span", {}, make("em"), make("em")));
          if (acts) node.append(make("i", {title: "Drag it to a ticket that waits for this one"}));
          node.dataset.box = box.id;
          nodes.set(box.id, node);
          space.append(node);
        }
        const look = looks(box), [repo, note] = node.querySelectorAll("em");
        set(node.querySelector("b"), "textContent", box.title || "Untitled Ticket");
        set(repo, "textContent", look.more ?? (box.repo || "No repo yet"));
        set(note, "textContent", look.note ?? "");
        if (look.kind) node.dataset.kind = look.kind;
        else delete node.dataset.kind;
        node.classList.toggle("chosen", box.id === shown.chosen);
        node.classList.toggle("from", box.id === shown.from);
        node.classList.toggle("marked", Boolean(shown.marked?.has(box.id)));
        node.classList.toggle("hint", Boolean(look.hint));
        node.setAttribute("aria-pressed", String(box.id === shown.chosen || Boolean(shown.marked?.has(box.id))));
        Object.assign(node.style, {left: `${box.x}px`, top: `${box.y}px`});
        right = Math.max(right, box.x + BOX.wide);
        low = Math.max(low, box.y + BOX.high);
      }
      Object.assign(space.style, {width: `${right + 80}px`, height: `${low + 80}px`});
      drawLinks();
    }

    function show(id) {
      nodes.get(id)?.scrollIntoView({block: "nearest", inline: "nearest"});
    }

    function near(id, across, down) {
      const from = shown.boxes.find((one) => one.id === id);
      if (!from) return shown.boxes[0]?.id ?? "";
      const far = (one) => {
        const x = one.x - from.x, y = one.y - from.y, ahead = x * across + y * down;
        return ahead > 0 ? ahead + 2 * Math.abs(x * down + y * across) : Infinity;
      };
      const best = shown.boxes.reduce((a, b) => far(b) < far(a) ? b : a);
      return far(best) < Infinity ? best.id : id;
    }

    space.addEventListener("click", (event) => {
      const box = event.target.closest(".plan-box");
      if (box && !acts) host.dispatchEvent(new CustomEvent("pick", {detail: box.dataset.box}));
    });
    if (acts) {
      cut.addEventListener("click", () => acts.unlink(...shown.link.split(" ")));
      host.addEventListener("pointerdown", (event) => {
        if (event.button || event.target === cut) return;
        const node = event.target.closest(".plan-box"), arrow = event.target.dataset?.link;
        if (arrow) return acts.pickLink(arrow);
        if (!node) return event.target === host || space.contains(event.target) ? acts.pick("") : null;
        const box = shown.boxes.find((one) => one.id === node.dataset.box), begun = at(event);
        held = event.target.matches("i") ? {link: box.id, now: begun} : {box, begun, from: {x: box.x, y: box.y}};
        node.setPointerCapture(event.pointerId);
      });
      host.addEventListener("pointermove", (event) => {
        if (!held) return;
        const now = at(event);
        if (held.link) {
          held.now = now;
          return drawLinks();
        }
        const x = now.x - held.begun.x, y = now.y - held.begun.y;
        if (!held.moved && Math.hypot(x, y) < 5) return;
        held.moved = true;
        const snap = (value) => Math.max(0, Math.round(value / STEP) * STEP);
        acts.move(held.box.id, snap(held.from.x + x), snap(held.from.y + y), false);
      });
      const drop = (event) => {
        const was = held;
        held = null;
        if (!was) return;
        if (was.link) {
          const over = document.elementFromPoint(event.clientX, event.clientY)?.closest(".plan-box");
          drawLinks();
          if (over && event.type === "pointerup") acts.link(was.link, over.dataset.box);
        } else if (was.moved) {
          acts.move(was.box.id, null, null, true);
        } else if (event.type === "pointerup") {
          acts.pick(was.box.id, event.shiftKey);
        }
      };
      host.addEventListener("pointerup", drop);
      host.addEventListener("pointercancel", drop);
    }
    return {draw, show, near};
  }

  /* Columns by how many tickets come before, each ticket near the ones it waits for. */
  function tidy(boxes, links) {
    const column = new Map(), rows = new Map();
    const deep = (id) => {
      if (!column.has(id)) {
        const before = links.filter(([, then]) => then === id).map(([first]) => deep(first));
        column.set(id, before.length ? Math.max(...before) + 1 : 0);
      }
      return column.get(id);
    };
    const columns = [];
    for (const box of boxes) (columns[deep(box.id)] ??= []).push(box);
    const placed = new Map();
    columns.forEach((list, across) => {
      const wanted = (box) => {
        const before = links.filter(([, then]) => then === box.id).map(([first]) => rows.get(first) ?? 0);
        return before.length ? before.reduce((a, b) => a + b, 0) / before.length : box.y / 1e5;
      };
      list.map((box) => [wanted(box), box]).sort(([a], [b]) => a - b).forEach(([, box], down) => {
        rows.set(box.id, down);
        placed.set(box.id, {x: 40 + across * (BOX.wide + 90), y: 40 + down * (BOX.high + 40)});
      });
    });
    return placed;
  }
"""
