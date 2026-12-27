// Up Next without a mouse: selecting a row, opening and claiming it, filtering and sorting.
import {mkdirSync, writeFileSync} from "node:fs";
import {drive, wait} from "./page.mjs";

let dir;
const ticket = (n) => ({repo: n % 2 ? "portal" : "billing", labels: ["ai-ready"], assignee: "me", title: `Ticket ${n}`, comments: [], url: `https://tickets.test/A-${n}`});
const save = (numbers) => writeFileSync(`${dir}/tracker.json`, JSON.stringify({tickets: Object.fromEntries(numbers.map((n) => [`A-${n}`, ticket(n)]))}));
const many = Array.from({length: 40}, (_, i) => i + 1);

await drive((folder) => {
  dir = folder;
  mkdirSync(`${dir}/state`);
  writeFileSync(`${dir}/factory.toml`, `[supervisor]\nstate_dir = "${dir}/state"\n[scope]\nuser = "me"\nprojects = ["A"]\nrepos = ["portal", "billing"]\n[tickets]\nkind = "file"\npath = "${dir}/tracker.json"\n[launcher]\nstart = ["true"]\nstop = ["true"]\n`);
  save(many);
  return ["factory.board", "--config", `${dir}/factory.toml`, "--serve", "0", "--no-open"];
}, async ({js, check, until, same, type, press, shot, problems}) => {
  await js(`window.box = (id) => document.querySelector('#' + id); box('warning').showModal = () => {}; box('warning').close();
    window.shown = () => [...document.querySelectorAll('#ready tbody tr')].filter((r) => !r.hidden);
    window.keys = () => shown().map((r) => r.children[1].textContent);
    window.sel = () => [...document.querySelectorAll('#ready tbody tr[aria-selected=true]')].filter((r) => !r.hidden).map((r) => r.children[1].textContent).join();
    window.clicks = []; document.addEventListener('click', (e) => { const a = e.target.closest('#ready a'); if (a) { e.preventDefault(); clicks.push(a.href + ' ' + a.target); } }, true);
    window.posts = []; const real = fetch; window.fetch = (...a) => { if (a[1]?.method === 'POST') posts.push(a[1].body.get('line')); return real(...a); }; true`);
  const hit = async (key, modifiers) => { await press(key, modifiers); await wait(60); };
  const claims = () => js("posts.filter((line) => line.startsWith('claim')).join()");
  await hit("2");
  await until("Up Next lists the tickets", "shown().length === 40");
  await hit("C", 8); await same("Shift+C with no row selected claims nothing", "posts.filter((l) => l.startsWith('claim')).length", 0);
  await hit("Enter"); await same("Enter with no row selected opens nothing", "clicks.length", 0);
  await hit("ArrowDown"); await same("an arrow selects the first row", "sel() === keys()[0]", true);
  await hit("ArrowDown"); await same("down", "sel() === keys()[1]", true);
  await hit("ArrowUp"); await hit("ArrowUp"); await same("up stops at the top", "sel() === keys()[0]", true);
  for (let i = 0; i < 45; i++) await press("ArrowDown");
  await wait(100);
  await same("the last row is selected and in view, below the header", "(() => { const row = document.querySelector('#ready tr[aria-selected=true]'), r = row.getBoundingClientRect(); return row === shown().at(-1) && r.top >= document.querySelector('header').offsetHeight && r.bottom <= innerHeight + 1; })()", true);
  await hit("Enter");
  await same("Enter opens its ticket in a new tab", "clicks.join() === `https://tickets.test/${sel()} _blank`", true);
  await js("window.was = sel(); window.first = document.querySelector('#ready tbody tr'); true");
  save([...many, 41]);
  await js("renew('ready --now')");
  await until("the list refreshes", "shown().length === 41 && !window.first.isConnected");
  await same("the selected row stays selected", "sel() === was", true);
  await shot("row");
  await same("every Claim button shows its key", "[...document.querySelectorAll('#ready [data-claim]')].every((b) => b.dataset.label === '\\u21e7C' && getComputedStyle(b, '::after').borderTopWidth === '1px')", true);
  await same("every drop-down shows its key inside it, at its right", "[...box('ready').querySelectorAll('select')].map((s) => { const k = s.nextElementSibling.getBoundingClientRect(), r = s.getBoundingClientRect(); return k.right < r.right && k.left > r.right - 60 && k.top >= r.top && k.bottom <= r.bottom && s.scrollWidth <= s.clientWidth ? s.nextElementSibling.textContent : 'bad'; }).join('')", "WRO");
  await js("box('filter').focus(); true"); await type("billing");
  await same("letters are text in the filter", "sel() === '' || sel() === was", true);
  await hit("Enter"); await same("Enter in the filter selects the first match", "sel() === keys()[0] && keys().length === 20", true);
  await hit("ArrowDown"); await same("hidden rows are skipped", "sel() === keys()[1]", true);
  await js("box('filter').value = ''; box('filter').dispatchEvent(new Event('input', {bubbles: true})); window.was = sel(); true");
  await same("the selection stays when the filter is cleared", "sel() !== ''", true);
  const column = () => js("(() => { const h = [...document.querySelectorAll('#ready th')].find((h) => h.ariaSort && h.ariaSort !== 'none'); return h.dataset.column + ' ' + h.ariaSort; })()");
  check("it starts by priority", await column() === "priority ascending", await column());
  await hit("s"); check("S sorts by the next column", await column() === "repos ascending", await column());
  await hit("d"); check("D turns the order around", await column() === "repos descending", await column());
  await hit("s"); await hit("s"); check("S goes round to the first column", await column() === "created descending", await column());
  await same("sorting keeps the selection", "sel() === was", true);
  for (const [key, label] of [["w", "When"], ["r", "Repo"], ["o", "Order"]]) {
    await hit(key); await same(`${key.toUpperCase()} goes to the ${label} drop-down`, "document.activeElement.getAttribute('aria-label')", label);
    await hit("s"); await hit("C", 8);
    await hit("Escape"); await same("Escape leaves it, keeping the selection", "document.activeElement.tagName + (sel() === was)", "BODYtrue");
  }
  check("keys do nothing in a drop-down", await claims() === "" && await column() === "created descending", await claims() + " " + await column());
  await hit("Escape"); await same("Escape again unselects", "sel()", "");
  await hit("ArrowDown"); await js("window.was = sel(); window.label = document.querySelector('#ready tr[aria-selected=true] [data-claim]'); true");
  await js("box('ready').querySelector('[data-claim=' + was + ']').disabled = true; true");
  await hit("C", 8); check("Shift+C does nothing when the button is off", await claims() === "", await claims());
  await js("box('ready').querySelector('[data-claim=' + was + ']').disabled = false; true");
  await hit("C", 8);
  await until("Shift+C claims the selected ticket, with the button's message", "posts.includes('claim ' + was) && box('ready').querySelector('[role=status]').textContent.startsWith('Claimed ' + was) && !keys().includes(was)");
  await same("no row is selected once it is gone", "sel()", "");
  const real = problems.filter((p) => !/favicon|404/.test(p));
  check("no script errors", real.length === 0, real.join("\n"));
});
