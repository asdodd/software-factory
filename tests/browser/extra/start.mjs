// Getting Started: the practice board opens on the tour, every button on the page goes somewhere, the tour can be left
// and picked up again, and the guide makes a repo's setup ticket.
import {drive, wait} from "../page.mjs";

await drive(() => ["factory.local", "try", "--limits", "requests", "--no-open", "--port", "0", "--pace", "4", "--tickets", "5", "--max-tickets", "9"], async ({js, check, until, same, press, send, shot, problems}) => {
  const setUp = "window.box = document.querySelector('#start'); window.step = () => tour.querySelector('h2').textContent; Object.defineProperty(window, 'tour', {configurable: true, get: () => window.card ??= document.querySelector('.tour')}); window.button = (name) => [...tour.querySelectorAll('button')].find((b) => b.textContent === name); true";
  await js(setUp);
  await until("the tour starts by itself", "Boolean(tour) && !tour.hidden && step() === 'Dashboard' && document.querySelectorAll('article').length > 0"); await shot("tour");
  const seen = new Set(), unmarked = [], names = [];
  for (let i = 0; i < 40; i++) {
    await wait(600);
    names.push(await js("step()"));
    const found = await js("[...document.querySelectorAll('.toured')].filter((one) => one.getClientRects().length).map((one) => one.dataset.page || (one.matches('[data-keys]') ? 'keys' : one.matches('[data-toggle]') ? 'toggle' : '-'))");
    if (!found.length) unmarked.push(names.at(-1));
    found.forEach((one) => seen.add(one));
    if (["Up Next", "Plan Work", "Hot Keys"].includes(names.at(-1))) await shot(`tour-${names.at(-1).replace(" ", "-")}`);
    if (names.at(-1) === "Hot Keys") check("its step opens the pop-up, with the tour in it", await js("document.querySelector('#keys').open && document.querySelector('#keys').contains(tour)"));
    if (await js("Boolean(button('Finish'))")) break;
    await press("j");
  }
  check("each step outlines what it is about", !unmarked.length, unmarked.join());
  const entries = await js("[...document.querySelectorAll('nav [data-page]')].map((b) => b.dataset.page).concat('keys', 'toggle')");
  check("every entry of the sidebar has a step", entries.every((one) => seen.has(one)), entries.filter((one) => !seen.has(one)).join());
  check("with the parts inside the pages", ["New Ticket", "Line Up", "Import Repos"].every((one) => names.includes(one)), names.join());
  await press("k"); await same("K goes back", "step()", "Hot Keys");
  await js("const jump = tour.querySelector('select'); jump.value = 'Planning'; jump.dispatchEvent(new Event('change')); true");
  await same("a group can be jumped to", "step() + location.hash", "Plan Work#planning");
  await js("button('Leave Tour').click()");
  await same("it can be left", "tour.hidden + String(document.querySelector('.toured'))", "truenull");
  await send("Page.reload"); await wait(1500); await js(setUp);
  await js("document.querySelector('nav [title^=\"Getting Started\"]').click()");
  await until("after a reload the page offers to go on", "/^Continue the Tour \\(\\d+ of \\d+\\)/.test(box.querySelector('[data-tour]').textContent) && !box.querySelector('[data-over]').hidden");
  await press("t"); await until("T picks it up at the same step", "Boolean(tour) && !tour.hidden && step() === 'Plan Work'");
  await js("button('Leave Tour').click()");

  await js("location.hash = 'start'; true");
  await until("the page lists what the board can do, and the repos", "!box.hidden && box.querySelectorAll('.can button').length > 30 && box.querySelectorAll('.repos > li').length > 2"); await shot("start");
  await same("for someone who is done it is short: all folded", "box.querySelectorAll('.can details[open]').length + box.querySelector('.steps').textContent", "0Your first ticket is finished");
  await same("a practice board offers no practice board", "box.querySelector('.safe').getClientRects().length", 0);
  await js("box.querySelectorAll('.can details').forEach((one) => { one.open = true; }); true"); await shot("start-open");
  const count = await js("box.querySelectorAll('.can button').length"), wrong = [];
  for (let i = 0; i < count; i++) {
    await js("location.hash = 'start'; true"); await wait(150);
    const [name, go, shown] = await js(`(() => { const one = box.querySelectorAll('.can button')[${i}]; one.click(); return [one.ariaLabel, one.dataset.go ?? '', one.dataset.show ?? '']; })()`);
    const there = shown ? `Boolean(document.querySelector('${shown}').classList.contains('toured'))`
      : go === "keys" ? "document.querySelector('#keys').open"
      : go === "context" ? "document.querySelector('#context').open"
      : `location.hash === '#${go}' && !document.querySelector('${{board: "main", issues: "#troubles"}[go] ?? `#${go}`}').hidden`;
    let ok = false;
    for (let t = 0; t < 40 && !ok; t++) { ok = await js(there); if (!ok) await wait(100); }
    if (!ok) wrong.push(name);
    await js("document.querySelectorAll('dialog[open]').forEach((one) => one.close()); true");
  }
  check("each button opens what it names", !wrong.length, wrong.join());

  await js("location.hash = 'trouble'; true");
  await until("Rough Tickets has a made-up one", "document.querySelector('#trouble section') !== null");
  await js("location.hash = 'issues'; true");
  await until("and Factory Issues a made-up problem, with no pop-up", "document.querySelector('#troubles').textContent.includes('made up') && !document.querySelector('#warning').open");
  await same("it is marked as practice", "document.title + Boolean(document.querySelector('.practice-stripe'))", "PRACTICE: Software Factorytrue");
  await js("location.hash = 'start'; true"); await wait(300);
  await js("window.count = box.querySelectorAll('[data-setup]').length; box.querySelector('[data-setup]').click()");
  await until("a setup ticket is made, and not offered again", "/^Made SIM-/.test(box.querySelector('.mine [role=status]').textContent) && box.querySelectorAll('[data-setup]').length === count - 1 && box.querySelector('.all').textContent.includes('Being Set Up')", 15000); await shot("start-made");
  await send("Emulation.setDeviceMetricsOverride", {width: 390, height: 844, deviceScaleFactor: 1, mobile: true}); await wait(500);
  await same("it fits a phone", "document.documentElement.scrollWidth <= 390", true); await shot("start-phone");
  check("no script errors", !problems.some((p) => !/favicon|404/.test(p)), problems.join("\n"));
}, {longest: 180});
