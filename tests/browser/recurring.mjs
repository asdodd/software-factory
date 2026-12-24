// Recurring: adding and editing a task, and what is done with what it found.
import {mkdirSync, readFileSync, writeFileSync} from "node:fs";
import {drive} from "./page.mjs";

let dir;
const tasks = () => JSON.parse(readFileSync(`${dir}/state/recurring.json`)).tasks;
const item = (id, title, more = {}) => writeFileSync(`${dir}/state/recurring/items/${id}.json`,
  JSON.stringify({id, task: "t1", repo: "portal", title, plan: "Because <b>it</b> helps.", state: "new", at: 1, ...more}));

await drive((folder) => {
  dir = folder;
  mkdirSync(`${dir}/state/recurring/items`, {recursive: true});
  writeFileSync(`${dir}/tracker.json`, '{"tickets": {}}');
  writeFileSync(`${dir}/factory.toml`, `[supervisor]\nstate_dir = "${dir}/state"\n[scope]\nuser = "me"\nprojects = ["portal"]\nrepos = ["portal"]\n[tickets]\nkind = "file"\npath = "${dir}/tracker.json"\n[launcher]\nstart = ["true"]\nstop = ["true"]\n`);
  item("aa", "Drop dead code");
  item("bb", "Split the parser", {branch: "ai/recur-bb", compare: "https://example.com/compare/ai/recur-bb"});
  return ["factory.board", "--config", `${dir}/factory.toml`, "--serve", "0", "--no-open", "--every", "1"];
}, async ({js, check, until, press, problems}) => {
  await js("window.page = document.querySelector('#recurring'); window.button = (item, label) => [...page.querySelectorAll(`[data-item=${item}] button, [data-task] button`)].find((b) => b.textContent === label); document.querySelector('#warning .x').click()");
  await press("6");
  await until("its key opens it", "!page.hidden && page.querySelectorAll('[data-item]').length === 2");
  check("what came from outside is shown as text", await js("page.querySelector('[data-item=aa]').textContent.includes('<b>it</b>')"));
  check("a branch can be compared, made an MR or deleted", await js("[...page.querySelectorAll('[data-item=bb] button')].map((b) => b.textContent).join() === 'Make MR,Delete Branch' && page.querySelector('[data-item=bb] a').href.endsWith('/compare/ai/recur-bb')"));
  await js("{ const f = page.querySelector('form'); f.elements.ask.value = 'small debt'; f.elements.repos.value = 'portal'; f.elements.every_days.value = '3'; f.requestSubmit() }");
  await until("a task is added", "page.querySelectorAll('[data-task]').length === 1 && page.querySelector('[data-task]').textContent.includes('every 3 days')");
  check("and saved", tasks()[0].ask === "small debt" && tasks()[0].output === "suggest");
  check("the form is cleared", await js("page.querySelector('form').elements.ask.value === ''"));
  await js("button('aa', 'Edit').click(); page.querySelector('form').elements.output.value = 'branch'; page.querySelector('form').requestSubmit()");
  await until("and edited in place", "page.querySelectorAll('[data-task]').length === 1 && page.querySelector('[data-task]').textContent.includes('Branches')");
  await js("button('bb', 'Delete Branch').click()");
  check("deleting a branch asks twice", await js("button('bb', 'Click Again to Delete Branch') !== undefined"));
  await js("button('aa', 'Dismiss').click()");
  await until("a dismissed item goes", "!page.querySelector('[data-item=aa]')");
  await js("button('bb', 'Make MR').click()");
  await until("making an MR makes its ticket", "!page.querySelector('[data-item=bb]')");
  await until("and says so", "page.querySelector('[role=status]').textContent === 'Made portal-1 and claimed it.'");
  check("on the tracker, claimed", JSON.parse(readFileSync(`${dir}/tracker.json`)).tickets["portal-1"].labels.includes("ai-claimed"));
  check("it fits the window", await js("document.documentElement.scrollWidth <= innerWidth"));
  const real = problems.filter((p) => !/favicon|404/.test(p));
  check("no script errors", real.length === 0, real.join("\n"));
});
