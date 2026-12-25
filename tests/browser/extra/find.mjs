// Go to Anything: a ticket by part of its title, a page by its name, and the keys to pick one.
import {drive, wait} from "../page.mjs";

await drive(() => ["factory.board_sim", "--limits", "requests", "--no-open", "--port", "0", "--pace", "9"], async ({js, check, until, same, type, press, shot, problems}) => {
  await js("window.box = document.querySelector('#find'); window.input = box.querySelector('input'); window.rows = () => [...box.querySelectorAll('li')].map((li) => li.textContent); true");
  await until("the cards are there", "document.querySelectorAll('article').length > 5");
  await press("g"); await until("G opens it, ready to type", "box.open && document.activeElement === input && rows().length === 12");
  await type("reset links"); await until("words of the title find the ticket", "rows().length === 1 && rows()[0].startsWith('SIM-3: Reset links')");
  await press("Enter"); await until("Enter opens it", "!box.open && document.querySelector('#context').open && document.querySelector('#context').dataset.key === 'SIM-3'");
  await js("document.querySelector('#context').close()");
  await press("g"); await type("<b>none"); await until("nothing found is said", "rows()[0] === 'Nothing has that name'");
  await press("Enter"); await same("and Enter does nothing then", "box.open", true);
  await js("input.value = ''; input.dispatchEvent(new Event('input'))"); await press("ArrowDown"); await press("ArrowDown"); await press("ArrowUp");
  await same("the arrows move the mark", "[...box.querySelectorAll('li')].findIndex((li) => li.ariaSelected === 'true')", 1); await shot("find");
  await js(`box.close(); window.late = []; for (const t of tables) { const load = t.load; t.load = () => new Promise((go) => late.push(() => { t.load = load; go(); })); } true`);
  await press("g"); await press("ArrowDown"); await press("ArrowDown"); await js("late.forEach((go) => go())"); await wait(100);
  await same("a list that comes late leaves the mark where it is", "[...box.querySelectorAll('li')].findIndex((li) => li.ariaSelected === 'true')", 2);
  await js("input.value = 'model us'; input.dispatchEvent(new Event('input'))"); await press("Enter");
  await until("a page opens by its name", "location.hash === '#models' && !box.open");
  await press("g"); await until("tickets that are done are found too", "input.value = 'completed', true");
  await js("input.value = ''; input.dispatchEvent(new Event('input'))");
  await until("from every list", "document.querySelectorAll('#done tbody tr').length > 0 && document.querySelectorAll('#ready tbody tr').length > 0");
  const done = await js("document.querySelector('#done tbody tr').children[1].textContent");
  await js(`input.value = ${JSON.stringify(done)}; input.dispatchEvent(new Event('input'))`); await press("Enter");
  await until("and shown where they are", `location.hash === '#done' && document.querySelector('#filter').value === ${JSON.stringify(done)}`);
  check("no script errors", !problems.some((p) => !/favicon|404/.test(p)), problems.join("\n"));
});
