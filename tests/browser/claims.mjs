// Up Next: listing, claiming, and what a refused claim says.
import {mkdirSync, readFileSync, writeFileSync} from "node:fs";
import {drive, wait} from "./page.mjs";

let dir;
const ticket = (n, more = {}) => ({repo: "portal", labels: ["ai-ready"], assignee: "me", title: `Ticket ${n}`, comments: [], ...more});
const save = (tickets, more = {}) => writeFileSync(`${dir}/tracker.json`, JSON.stringify({tickets, ...more}));

await drive((folder) => {
  dir = folder;
  mkdirSync(`${dir}/state`);
  writeFileSync(`${dir}/factory.toml`, `[supervisor]\nstate_dir = "${dir}/state"\n[scope]\nuser = "me"\nprojects = ["A"]\nrepos = ["portal"]\n[tickets]\nkind = "file"\npath = "${dir}/tracker.json"\n[launcher]\nstart = ["true"]\nstop = ["true"]\n`);
  writeFileSync(`${dir}/state/up-next.json`, JSON.stringify({at: Date.now() / 1000 - 120, auto: false, tickets: [{key: "A-1", title: "Ticket 1", priority: ""}]}));
  save({"A-1": ticket(1), "A-2": ticket(2)});
  return ["factory.board", "--config", `${dir}/factory.toml`, "--serve", "0", "--no-open"];
}, async ({js, check, until, press, problems}) => {
  await js("window.box = (id) => document.querySelector('#' + id); window.rows = () => [...document.querySelectorAll('#ready tbody tr')].map((r) => r.children[1].textContent).join(); box('warning').showModal = () => {}; box('warning').close()");
  check("the dashboard alone does not ask for the list again", JSON.parse(readFileSync(`${dir}/state/up-next.json`)).tickets.length === 1);
  const open = (page) => js(`document.querySelector('[data-page=${page}]').click()`);
  await open("ready");
  await until("a list over a minute old is refreshed on opening", "rows() === 'A-1,A-2' && box('ready').querySelector('.age').textContent === 'Listed just now'");
  save({"A-1": ticket(1), "A-2": ticket(2), "A-3": ticket(3)});
  await open("board"); await open("ready"); await wait(2500);
  check("a newer one is not", await js("rows() === 'A-1,A-2'"), await js("rows()"));
  save({"A-1": ticket(1, {labels: ["ai-ready", "ai-claimed"], comments: [{at: Date.now() / 1000, author: "bob", text: "[factory] claim: bob's factory agent is taking this ticket."}]}), "A-2": ticket(2), "A-3": ticket(3)});
  await js("document.querySelector('[data-claim=A-1]').click()");
  await until("losing a race pops up, and says who has it", "box('refused').open && box('refused').querySelector('h2').textContent === 'A-1 Was Not Claimed' && box('refused').querySelector('.why').textContent === 'Bob already claimed A-1'");
  await until("the list then drops it", "rows() === 'A-2,A-3'");
  save({"A-2": ticket(2), "A-3": ticket(3, {text: "Waits for: #2"})});
  await js("renew('ready --now')");
  await until("a ticket that waits for another says so, and can't be claimed", "document.querySelector('[data-claim=A-3]').disabled && document.querySelector('#ready .waits').textContent === 'Waits for A-2' && !document.querySelector('[data-claim=A-2]').disabled");
  await press("Escape"); await press("Escape");
  check("the popup stays until its X", await js("box('refused').open"));
  await js("box('refused').querySelector('.x').click()");
  check("the X closes it", await js("!box('refused').open"));
  save({"A-2": ticket(2), "A-3": ticket(3)}, {down: "Jira"});
  await js("document.querySelector('[data-claim=A-2]').click()");
  await until("a claim pops up when Jira is down", "box('refused').open && box('refused').querySelector('.why').textContent === 'Jira did not answer'");
  await js("box('refused').querySelector('.x').click()");
  save({"A-2": ticket(2), "A-3": ticket(3)});
  await until("claims can be made again", "!document.querySelector('[data-claim=A-2]').disabled && box('ready').querySelector('.age').textContent !== 'Refreshing...'");
  await js("document.querySelector('[data-claim=A-2]').click()");
  await until("one that works has no popup", "box('ready').querySelector('[role=status]').textContent.startsWith('Claimed A-2') && !box('refused').open && rows() === 'A-3'");
  save({"A-3": ticket(3, {text: "Waits for: #4"}), "A-4": ticket(4)});
  await js("window.plain = window.fetch; window.fetch = async (url, more) => { const reply = await plain(url, more), sent = String(more?.body); if (sent.includes('ready')) await new Promise((done) => { window.finish = done; }); else if (window.answered && !more?.body) await new Promise((done) => setTimeout(done, 400)); if (sent.includes('claim')) { window.answered = true; setTimeout(() => finish(), 100); } return reply; }; renew('ready --now'); 0");
  await until("a refresh is under way", "window.finish !== undefined");
  await js("{ const b = document.querySelector('[data-claim=A-3]'); b.disabled = false; b.click(); 0 }");
  await until("a refused claim says why, though a refresh ends just then", "box('refused').open && box('refused').querySelector('.why').textContent.includes('waits for A-4')");
  const real = problems.filter((p) => !/400 \(Bad Request\)|favicon|404/.test(p));
  check("no script errors", real.length === 0, real.join("\n"));
});
