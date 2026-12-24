// Model Usage: what it lists, sorts and says.
import {mkdirSync, writeFileSync} from "node:fs";
import {drive, wait} from "./page.mjs";

let dir;
const model = (name, chosen, shares, ...limits) => ({model: `${name}-id`, name, chosen, shares, limits: limits.map(([unit, limit, left, per]) => ({unit, limit, left, per}))});
const save = (...models) => writeFileSync(`${dir}/state/limits.json`, JSON.stringify({at: Date.now() / 1000 - 180, models}));
const opus = (left) => model("Opus", true, [], ["requests", 300, left, ""]);
const haiku = model("Haiku", true, [], ["requests", 4000, 3900, "minute"], ["input tokens", 2000000, 400000, "minute"]);
const fable = model("Fable", false, ["fable-old"], ["input tokens", 500000, null, "minute"]);

await drive((folder) => {
  dir = folder;
  mkdirSync(`${dir}/state`);
  writeFileSync(`${dir}/tracker.json`, '{"tickets": {}}');
  writeFileSync(`${dir}/factory.toml`, `[supervisor]\nstate_dir = "${dir}/state"\n[scope]\nuser = "me"\nprojects = ["A"]\nrepos = ["portal"]\n[tickets]\nkind = "file"\npath = "${dir}/tracker.json"\n[launcher]\nstart = ["true"]\nstop = ["true"]\n`);
  return ["factory.board", "--config", `${dir}/factory.toml`, "--serve", "0", "--no-open", "--every", "1"];
}, async ({js, check, until, problems}) => {
  await js("window.page = document.querySelector('#models'); window.names = () => [...page.querySelectorAll('tbody tr:not([hidden]) b')].map((b) => b.textContent).join(); window.head = (i) => page.querySelectorAll('th button')[i]; document.querySelector('[data-page=models]').click()");
  await until("with no models it says why", "!page.hidden && page.querySelector('.none').textContent.includes('[limits]') && page.querySelector('table').hidden");
  save(opus(212), haiku, fable);
  await until("every model is listed, chosen or not", "names() === 'Opus,Haiku,Fable'");
  check("a column for each unit", await js("[...page.querySelectorAll('th')].map((h) => h.textContent).join()") === "Model,Requests,Input Tokens");
  check("count and age", await js("page.querySelector('.count').textContent + ' ' + page.querySelector('.age').textContent") === "3 of 3 models Reported 3m ago");
  check("only what is left has a bar", await js("page.querySelectorAll('meter').length") === 3 && await js("page.innerText.includes('500K per minute')"));
  await until("the dashboard bars show the chosen ones and the tightest limit", "document.querySelector('#limits').textContent.includes('212 of 300 requests') && document.querySelector('#limits').textContent.includes('400K of 2M input tokens') && !document.querySelector('#limits').textContent.includes('Fable')");
  await js("head(1).click()");
  check("a title sorts by its column", await js("names()") === "Fable,Opus,Haiku", await js("names()"));
  await js("head(1).click()");
  check("and again turns it round", await js("names()") === "Haiku,Opus,Fable", await js("names()"));
  await js("head(1).focus()");
  save(opus(100), haiku, fable);
  await until("new numbers arrive by themselves", "page.innerText.includes('100 of 300')");
  check("the order and the focus stay", await js("names() === 'Haiku,Opus,Fable' && document.activeElement === head(1)"), await js("names()"));
  await js("const f = document.querySelector('#filter'); f.value = 'fable-old'; f.dispatchEvent(new Event('input'))");
  check("the search bar filters it", await js("names()") === "Fable", await js("names()"));
  check("it fits the window", await js("document.documentElement.scrollWidth <= innerWidth"));
  const real = problems.filter((p) => !/favicon|404/.test(p));
  check("no script errors", real.length === 0, real.join("\n"));
});
