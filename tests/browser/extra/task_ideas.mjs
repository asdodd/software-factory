// Task Ideas: an idea opens Add Task filled in, and is saved only by the person.
import {drive} from "../page.mjs";

await drive(() => ["factory.board_sim", "--limits", "requests", "--no-open", "--port", "0", "--pace", "4", "--tickets", "5"], async ({send, js, check, until, same, press, shot, problems}) => {
  await js("window.box = document.querySelector('#ideas'); window.task = document.querySelector('#task'); window.field = (name) => task.querySelector('form').elements[name]; window.tasks = () => document.querySelectorAll('#recurring li[data-task]').length; document.querySelector('[data-page=recurring]').click()");
  await until("the tasks are listed", "tasks() > 0"); const before = await js("tasks()");
  await press("t"); await until("T opens the ideas", "box.open && box.querySelectorAll('[data-idea]').length > 5"); await shot("task-ideas");
  await js("window.tags = (where) => [...where.querySelectorAll('.skill')].map((one) => one.textContent).join()");
  await js("window.idea = (name) => [...box.querySelectorAll('[data-idea]')].find((b) => b.textContent === name)");
  const upkeep = "improve-codebase-architecture,codebase-design,unslop,type-safety,performance-principles,writing-for-agents";
  await same("an idea's skills are tags", "tags(idea('Weekly Maintenance').parentElement)", upkeep);
  await js("idea('Weekly Maintenance').click()");
  await until("and are listed under the box", "task.open && !box.open");
  await same("all of them", "tags(task)", upkeep); await shot("task-ideas-skills");
  for (const width of [390, 1400]) {
    await send("Emulation.setDeviceMetricsOverride", {width, height: 900, deviceScaleFactor: 1, mobile: width < 700});
    check(`the form fits at ${width}px`, await js("task.scrollWidth <= task.clientWidth")); await shot(`task-ideas-skills-${width}`);
  }
  await js("task.querySelector('[data-close]').click()"); await until("the form closes", "!task.open");
  await send("Emulation.setDeviceMetricsOverride", {width: 390, height: 900, deviceScaleFactor: 1, mobile: true});
  await press("t"); await until("the ideas open again", "box.open");
  await js("idea('Weekly Maintenance').scrollIntoView()");
  check("tags in the ideas fit a phone", await js("box.scrollWidth <= box.clientWidth")); await shot("task-ideas-390");
  await send("Emulation.setDeviceMetricsOverride", {width: 1400, height: 900, deviceScaleFactor: 1, mobile: false});
  await shot("task-ideas-1400");
  await js("[...box.querySelectorAll('[data-idea]')].find((b) => b.textContent === 'Find Code Nobody Uses').click()");
  await until("one opens the form, filled in", "!box.open && task.open && field('name').value === 'Find Code Nobody Uses' && field('ask').value.startsWith('Find functions')");
  await same("with how often, and as suggestions", "[field('kind').value, field('n').value, field('unit').value, field('output').value].join()", "every,4,weeks,suggest");
  await same("nothing is saved yet", "tasks()", before); await shot("task-ideas-form");
  await js("task.querySelector('[data-all]').checked || task.querySelector('[data-all]').click()");
  await press("Enter", 2); await until("saving adds it", `tasks() === ${before + 1} && !task.open`);
  check("no script errors", !problems.some((p) => !/favicon|404/.test(p)), problems.join("\n"));
});
