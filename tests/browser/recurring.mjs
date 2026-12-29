// Recurring: the popups, the schedules, editing a suggestion, its buttons and the arrow keys.
import {mkdirSync, readFileSync, writeFileSync} from "node:fs";
import {drive, wait} from "./page.mjs";

const SHIFT = 8, CTRL = 2;
let dir;
const tasks = () => JSON.parse(readFileSync(`${dir}/state/recurring.json`)).tasks;
const saved = (id) => JSON.parse(readFileSync(`${dir}/state/recurring/items/${id}.json`));
const item = (id, title, more = {}) => writeFileSync(`${dir}/state/recurring/items/${id}.json`,
  JSON.stringify({id, task: "t1", repo: "portal", title, plan: "Because <b>it</b> helps `run()`.", state: "new",
    at: 1, ...more}));

await drive((folder) => {
  dir = folder;
  mkdirSync(`${dir}/state/recurring/items`, {recursive: true});
  writeFileSync(`${dir}/tracker.json`, '{"tickets": {}}');
  writeFileSync(`${dir}/factory.toml`, `[supervisor]\nstate_dir = "${dir}/state"\n[scope]\nuser = "me"\nprojects = ["portal"]\nrepos = ["portal", "billing", "reports", "search", "payroll-by-acme"]\n[tickets]\nkind = "file"\npath = "${dir}/tracker.json"\n[launcher]\nstart = ["true"]\nstop = ["true"]\n`);
  mkdirSync(`${dir}/state/lessons`, {recursive: true});
  writeFileSync(`${dir}/state/lessons/l1.json`, '{"id": "l1", "key": "portal-1", "at": 1, "text": "A lesson."}');
  item("aa", "Drop dead code", {at: 1});
  item("bb", "Split the parser", {at: 2, branch: "ai/recur-0a1b2c3d", compare: "https://example.com/compare/ai/recur-bb"});
  item("cc", "Name the constants", {at: 3});
  return ["factory.board", "--config", `${dir}/factory.toml`, "--serve", "0", "--no-open", "--every", "1"];
}, async ({send, js, check, until, same, press, type, shot, problems}) => {
  await js(`window.page = document.querySelector('#recurring');
    window.pop = (id) => document.querySelector('#' + id);
    window.form = (id) => pop(id).querySelector('form');
    window.button = (item, label) => [...page.querySelectorAll('[data-item=' + item + '] button, [data-task] button')].find((b) => b.textContent === label);
    window.chosen = () => { const row = page.querySelector('[aria-selected=true]'); return row ? row.dataset.item ?? 'task' : ''; };
    window.outlineFits = () => { const row = page.querySelector('[aria-selected=true]'), style = getComputedStyle(row),
      by = parseFloat(style.outlineWidth) + parseFloat(style.outlineOffset), inner = row.getBoundingClientRect(),
      outer = page.getBoundingClientRect();
      return by > 0 && inner.left - by >= outer.left && inner.right + by <= outer.right && inner.top - by >= outer.top
        && inner.bottom + by <= outer.bottom; };
    window.inLine = () => new Set([...page.querySelectorAll('.bar h2, .found h3:not(li h3), .found li')]
      .map((one) => Math.round(one.getBoundingClientRect().left))).size === 1;
    window.oneLine = () => { const [a, b] = ['a', 'span'].map((tag) => page.querySelector('[data-item=bb] .links ' + tag)
      .getBoundingClientRect()); return b.left > a.right && Math.abs(a.top + a.bottom - b.top - b.bottom) <= 2
      && a.height < 36; };
    window.flush = () => { const box = (one) => pop('task').querySelector(one).getBoundingClientRect();
      const wrapped = box('[name=repos]').top >= box('[data-all]').bottom ? ['[name=repos]'] : [];
      return new Set(['[name=name]', 'legend', '[data-all]', '[name=days]', ...wrapped].filter((one) => box(one).width)
        .map((one) => Math.round(box(one).left))).size === 1; };
    window.pop('warning').showModal = () => {}; window.pop('warning').close()`);
  await js("document.querySelector('nav [data-page=recurring]').click()");
  await until("its page opens", "!page.hidden && page.querySelectorAll('[data-item]').length === 3");
  check("what came from outside is shown as text", await js("page.querySelector('[data-item=aa]').textContent.includes('<b>it</b>')"));
  await same("backticks are shown as code", "page.querySelector('[data-item=aa] code').textContent", "run()");
  await until("it says a lesson waits and when the run is",
    "page.querySelector('.lessons')?.textContent.includes('1 lesson is waiting.Next run')");
  check("the form is not on the page", await js("!page.querySelector('form')"));
  check("a built branch says why it can't be edited", await js("page.querySelector('[data-item=bb]').textContent.includes(\"can't be edited\") && !button('bb', 'Edit')"));
  await same("a row's buttons have no hot keys", "page.querySelectorAll('.found [data-hot]').length", 0);

  const screen = (width) => send("Emulation.setDeviceMetricsOverride",
    {width, height: 900, deviceScaleFactor: 1, mobile: width < 700});
  for (const width of [1400, 390]) {
    await screen(width);
    await press("ArrowDown");
    check(`the outline shows on all sides at ${width}px`, await js("outlineFits()"));
    check(`rows stay in line with the headings at ${width}px`, await js("inLine()"));
    check(`a built branch sits level with its link at ${width}px`, await js("oneLine()"));
    await shot(`recurring-selected-${width}`);
    await press("Escape");
  }
  await screen(1400);

  await press("n");
  await until("N opens Add Task", "pop('task').open && pop('task').querySelector('h2').textContent === 'Add Task'");
  await press("Escape");
  check("Escape does not close it", await js("pop('task').open"));
  await js("form('task').elements.ask.focus()");
  await press("Escape");
  check("Escape only leaves a text box", await js("pop('task').open && !document.activeElement.matches('textarea')"));
  await press("x");
  check("X closes it", await js("!pop('task').open"));

  await press("n");
  await js("form('task').elements.ask.value = 'small debt'; form('task').elements.ask.focus()");
  await press("Enter", CTRL);
  await until("a refused save says why", "form('task').querySelector('[role=status]').textContent.includes('repos')");
  check("and keeps what was typed", await js("pop('task').open && form('task').elements.ask.value === 'small debt'"));
  await js("pop('task').querySelector('[data-all]').click()");
  await same("All Repos ticks every repo", "[...form('task').querySelectorAll('[name=repos]:checked')].length", 5);
  await js("const f = form('task').elements; f.kind.value = 'weekly'; f.kind.dispatchEvent(new Event('change', {bubbles: true})); form('task').querySelector('[name=days][value=\"0\"]').click(); form('task').querySelector('[name=days][value=\"3\"]').click(); f.at.value = '07:30'; f.name.focus()");
  check("the popup's labels and boxes line up", await js("flush()"));
  await shot("recurring-popup");
  await press("Enter");
  await until("Enter in a one-line box saves", "!pop('task').open && page.querySelectorAll('[data-task]').length === 1");
  await until("the schedule is shown", "page.querySelector('[data-task]').textContent.includes('Mon, Thu at 07:30')");
  check("with when it runs next", await js("/Next run \\d{4}-/.test(page.querySelector('[data-task]').textContent)"));
  check("and saved", tasks()[0].ask === "small debt" && tasks()[0].schedule.days.join() === "0,3" && tasks()[0].repos.length === 5);

  await press("ArrowDown");
  await same("the down arrow selects the first item", "chosen()", "aa");
  await press("ArrowDown");
  await press("ArrowDown");
  await press("ArrowDown");
  await same("and goes on into the tasks", "chosen()", "task");
  check("without a text box", await js("!document.activeElement.matches('input, textarea, select')"));
  await js("page.querySelector('[data-task] [data-edit]').click()");
  await until("Edit opens the task", "pop('task').open && form('task').elements.ask.value === 'small debt' && form('task').elements.kind.value === 'weekly'");
  await js("form('task').elements.name.value = 'Debt'; form('task').requestSubmit()");
  await until("edited in place", "!pop('task').open && page.querySelector('[data-task] h3').textContent.startsWith('Debt')");
  item("aa", "Drop dead code", {task: tasks()[0].id});
  await until("a suggestion says which task it came from", "page.querySelector('[data-item=aa]').textContent.includes('From Debt')");
  await same("the selection stays through a refresh", "chosen()", "task");
  await js("button('aa', 'Pause').click()");
  await until("Pause pauses", "page.querySelector('[data-task]').textContent.includes('Paused')");
  await js("button('aa', 'Resume').click()");
  await until("and Resume resumes", "!!button('aa', 'Pause')");
  await wait(500);
  await js("button('aa', 'Run Now').click()");
  await until("Run Now runs it now", "page.querySelector('[data-task]').textContent.includes('when an agent is free')");
  await js("button('aa', 'Remove').click()");
  check("Remove asks twice", await js("!!button('aa', 'Click Again to Remove')") && tasks().length === 1);
  await js("button('aa', 'Click Again to Remove').click()");
  await until("and removes on the second click", "!page.querySelector('[data-task]')");
  await press("ArrowUp");
  await press("Escape");
  await same("Escape unselects", "chosen()", "");

  await press("ArrowUp");
  await press("ArrowUp");
  await press("ArrowUp");
  await press("ArrowUp");
  await same("the up arrow reaches the first", "chosen()", "aa");
  await press("Tab");
  await same("Tab goes on to its first button", "document.activeElement === button('aa', 'Make Ticket + MR')", true);
  await js("button('aa', 'Edit').click()");
  await until("Edit opens a suggestion", "pop('reword').open && form('reword').elements.title.value === 'Drop dead code'");
  await js("form('reword').elements.title.value = 'Drop the dead  helper'; form('reword').elements.plan.value = 'Keep  two spaces.\\n  And indents.'; form('reword').elements.plan.focus()");
  await press("Enter", CTRL);
  await until("the save key works in the big box", "!pop('reword').open && page.querySelector('[data-item=aa] h3').textContent.startsWith('Drop the dead')");
  check("spaces and lines are kept", saved("aa").plan === "Keep  two spaces.\n  And indents." && saved("aa").found_as === "Drop dead code");
  await js("button('aa', 'Dismiss').click()");
  await until("Dismiss dismisses", "!page.querySelector('[data-item=aa]')");
  await js("button('bb', 'Delete Branch').click()");
  check("deleting a branch asks twice", await js("!!button('bb', 'Click Again to Delete Branch')"));
  await js("document.activeElement.blur(); button('bb', 'Make MR').click()");
  await until("Make MR makes its ticket", "!page.querySelector('[data-item=bb]')");
  await until("and says so", "page.querySelector('[role=status]').textContent === 'Made portal-1 and claimed it.'");
  await js("button('cc', 'Make Ticket + Branch').click()");
  await until("Make Ticket + Branch makes both", "!page.querySelector('[data-item=cc]')");
  check("on the tracker, claimed", JSON.parse(readFileSync(`${dir}/tracker.json`)).tickets["portal-2"].labels.includes("ai-claimed"));
  await press("?", SHIFT);
  await until("? shows the hot keys", "pop('keys').open");
  check("the list of keys names none for a row", await js("!/Shift\\+(M|R|K)/.test(pop('keys').innerText)"));
  await press("x");

  await js("window.under = () => [...pop('task').querySelectorAll('.skills .skill')].map((one) => one.textContent).join()");
  await js("page.querySelector('[data-add]').click()");
  const typed = (text) => js(`{ const box = form('task').elements.ask; box.value = ${JSON.stringify(text)}; box.dispatchEvent(new Event('input', {bubbles: true})) }`);
  for (const [text, found] of [["Review the design and say how to deploy it", ""],
    ["Find loose type-safety and missing rate-limit handling", ""],
    [".claude/skills/retro/SKILL.md and unslop.py", ""],
    ["Run unslop, then the retro skill and /how with `deploy`", "unslop,retro,how,deploy"],
    ["Follow the review and design skills", "review,design"],
    ["These skills where they fit: review to read it, type-safety for types, and design for AGENTS.md.",
      "review,type-safety,design"]]) {
    await typed(text);
    await same(`under the box: ${text}`, "under()", found);
  }
  const long = "Find padded and unclear text in docs and in comments with unslop, then the retro skill";
  await typed(long);
  await js("pop('task').querySelector('[data-all]').click(); form('task').requestSubmit()");
  await until("a task that names skills is saved", "!pop('task').open && !!page.querySelector('[data-task] .skill')");
  await same("its row tags those that its cut heading doesn't show",
    "[...page.querySelectorAll('[data-task] .skills .skill')].map((one) => one.textContent).join()", "unslop,retro");
  check("the cut heading leaves out the name it would break",
    await js("page.querySelector('[data-task] h3 bdi').textContent.endsWith('comments with\u2026')"));
  await js("page.querySelector('[data-task] [data-edit]').click(); form('task').elements.name.value = 'Tidy with unslop'; form('task').requestSubmit()");
  await until("a name is tagged in the heading", "!pop('task').open && !!page.querySelector('[data-task] h3 .skill')");
  await same("and not again below", "[...page.querySelectorAll('[data-task] .skills .skill')].map((one) => one.textContent).join()", "retro");
  await same("a tag says on hover what the skill is", "page.querySelector('[data-task] .skill').title",
    "A skill of the factory: Remove AI writing patterns from prose.");
  const {nodes} = await send("Accessibility.getFullAXTree");
  check("and to a screen reader", nodes.some((node) => node.name?.value?.includes(", A skill of the factory: Remove AI")));
  check("it fits the window", await js("document.documentElement.scrollWidth <= innerWidth"));
  await shot("recurring-wide");
  await send("Emulation.setDeviceMetricsOverride", {width: 390, height: 800, deviceScaleFactor: 1, mobile: true});
  check("and a phone", await js("document.documentElement.scrollWidth <= innerWidth"));
  await shot("recurring-phone");
  await js("page.querySelector('[data-task] [data-edit]').click()");
  check("the tags under the box fit a phone", await js("pop('task').scrollWidth <= pop('task').clientWidth"));
  await shot("recurring-phone-skills");
  await press("x");
  await js("page.querySelector('[data-add]').click()");
  check("as does the popup", await js("pop('task').scrollWidth <= pop('task').clientWidth && pop('task').getBoundingClientRect().right <= innerWidth"));
  await js("{ const f = form('task').elements; f.kind.value = 'weekly'; f.kind.dispatchEvent(new Event('change', {bubbles: true})) }");
  check("and lines up there too", await js("flush()"));
  await shot("recurring-phone-popup");
  const real = problems.filter((p) => !/favicon|404|400/.test(p));
  check("no script errors", real.length === 0, real.join("\n"));
});
