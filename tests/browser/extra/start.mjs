// Getting Started: the practice board opens on the tour, every button on the page goes somewhere, the tour can be left
// and picked up again, and the guide makes a repo's setup ticket
// for the branches picked.
import {drive, wait} from "../page.mjs";

await drive(() => ["factory.local", "try", "--limits", "requests", "--no-open", "--port", "0", "--pace", "4", "--tickets", "5", "--max-tickets", "9"], async ({js, check, until, same, press, send, shot, problems}) => {
  const setUp = "window.box = document.querySelector('#start'); window.step = () => tour.querySelector('h2').textContent; Object.defineProperty(window, 'tour', {configurable: true, get: () => window.card ??= document.querySelector('.tour')}); window.button = (name) => [...tour.querySelectorAll('button')].find((b) => b.textContent === name); true";
  await js(setUp);
  await until("the tour starts by itself", "Boolean(tour) && !tour.hidden && step() === 'What This Is For' && document.querySelectorAll('article').length > 0"); await shot("tour");
  await same("with the goal, before anything is outlined", "Boolean(button('Start Tour')) + String(document.querySelector('.toured'))", "truenull");
  await js("button('Start Tour').click()");
  await same("then the Dashboard", "step()", "Dashboard");
  const opens = {"View Full Context": ["#context", ".page .context"], "Set Up With Agent": ["#setup-chat", ".turn[data-who=agent]"], "Hot Keys": ["#keys", "[data-for]"]};
  const left = [], seen = new Set(), unmarked = [], unseen = [], names = [];
  for (let i = 0; i < 50; i++) {
    await wait(600);
    names.push(await js("step()"));
    const found = await js("[...document.querySelectorAll('.toured')].filter((one) => one.getClientRects().length).map((one) => one.dataset.page || (one.matches('[data-keys]') ? 'keys' : one.matches('[data-toggle]') ? 'toggle' : '-'))");
    if (!found.length) unmarked.push(names.at(-1));
    const inView = "[...document.querySelectorAll('.toured')].filter((one) => !one.closest('nav') && one.getClientRects().length).every((one) => { const {top} = one.getBoundingClientRect(); const box = tour.getBoundingClientRect(), side = one.getBoundingClientRect(); return top >= 0 && (top < box.top || (top < innerHeight && (side.right <= box.left || side.left >= box.right))); })";
    let shown = false;
    for (let t = 0; t < 20 && !shown; t++) { shown = names.at(-1) in opens || await js(inView); if (!shown) await wait(100); }
    if (!shown) unseen.push(names.at(-1));
    found.forEach((one) => seen.add(one));
    if (["Up Next", "Plan Work", "Hot Keys", "What Is New", "Task Ideas", "Check Operations", "Paste Keys", "Models", "Your Repos"].includes(names.at(-1))) await shot(`tour-${names.at(-1).replaceAll(" ", "-")}`);
    if (names.at(-1) in opens) {
      const [box, part] = opens[names.at(-1)];
      await until(`${names.at(-1)} opens, with the tour in it`, `document.querySelector('${box}').open && document.querySelector('${box}').contains(tour) && Boolean(document.querySelector('${box} ${part}'))`, 15000);
      await shot(`tour-${names.at(-1).replaceAll(" ", "-")}`);
    } else if (await js("document.querySelector('dialog[open]') !== null")) left.push(names.at(-1));
    if (names.at(-1) === "Paste Keys") {
      await same("Paste Keys shows the box and the names, never a value", "(() => { const keys = document.querySelector('#environment-settings .keys.toured'); return Boolean(keys.querySelector('textarea')) + String(keys.textContent.includes('AWS_SECRET_ACCESS_KEY')) + document.querySelector('#environment-settings').innerHTML.includes('made-up-secret'); })()", "truetruefalse");
    }
    if (await js("Boolean(button('Finish'))")) break;
    await press("j");
  }
  check("each step outlines what it is about", !unmarked.length, unmarked.join());
  check("and has it on the screen", !unseen.length, unseen.join());
  check("what a step opened is closed at the next", !left.length, left.join());
  const entries = await js("[...document.querySelectorAll('nav [data-page]')].map((b) => b.dataset.page).concat('keys', 'toggle')");
  check("every entry of the sidebar has a step", entries.every((one) => seen.has(one)), entries.filter((one) => !seen.has(one)).join());
  check("with the parts inside the pages", ["A Card", "May Be Stuck", "Agents Working", "View Full Context", "What Is New", "New Ticket", "Line Up", "Task Ideas", "Check Operations", "Paste Keys", "Set Up With Agent", "Models", "Import Repos", "Your Repos"].every((one) => names.includes(one)), names.join());
  await press("k"); await same("K goes back", "step()", "Factory Issues");
  const goTo = (group) => js(`(() => { const jump = tour.querySelector('select'); jump.value = '${group}'; jump.dispatchEvent(new Event('change')); return true; })()`);
  const next = () => js("button('Next') ? (button('Next').click(), true) : false");
  const marked = "[...document.querySelectorAll('.toured')].filter((one) => one.getClientRects().length)";
  check("the panel is shown after the Dashboard's steps", names[names.indexOf("Collapse Sidebar") - 1] === "Halt All Tickets" && names[names.indexOf("Collapse Sidebar") + 1] === "Up Next", names.join());
  await goTo("Dashboard"); await next();
  await until("only the Needs You column is outlined", `step() === 'Needs You' && ${marked}.filter((one) => one.matches('main > section')).length === 1 && ${marked}.some((one) => one.querySelector('h2')?.dataset.name === 'Needs You')`);
  await next();
  await until("one card is opened and outlined", `step() === 'A Card' && ${marked}.filter((one) => one.matches('article.open')).length === 1 && document.querySelectorAll('article.open').length === 1`);
  await wait(600);
  await same("the card the tour opens is not counted as your try", "tour.querySelector('.try.done')", null);
  await same("and the tour's box leaves it in sight", "(() => { const a = tour.getBoundingClientRect(), b = document.querySelector('article.open').getBoundingClientRect(); return b.right <= a.left || b.left >= a.right || b.bottom <= a.top || b.top >= a.bottom; })()", true);
  await js("window.first = document.querySelector('article.open h3').textContent; document.querySelector('main article:not(.open) h3 button').click(); true");
  await until("the outline follows a click on another card, and the try is done", "document.querySelector('article.open h3').textContent !== first && document.querySelector('article.open').classList.contains('toured') && tour.querySelector('.try.done') !== null");
  await js("location.hash = 'activity'; true");
  await until("wandering off is noticed, and nothing wrong is outlined", `button('Take Me Back') !== undefined && ${marked}.every((one) => tour.contains(one))`);
  await js("button('Take Me Back').click()");
  await until("and can be undone", "location.hash === '#board' && document.querySelector('article.open').classList.contains('toured')");
  await js("[...document.querySelectorAll('article.open button')].find((one) => one.value === 'context').click()");
  await until("a window opened by hand takes the tour with it", "document.querySelector('#context').open && document.querySelector('#context').contains(tour) && button('Take Me Back') !== undefined");
  await js("button('Take Me Back').click()");
  await until("and Take Me Back closes it", "!document.querySelector('#context').open && !tour.closest('dialog')");

  const groups = ["Dashboard", "Tickets", "Planning", "Monitoring", "Factory Reports", "Learning", "Settings & Help"], missed = [];
  for (const group of groups) {
    await goTo(group);
    for (let i = 0; i < 20 && await js("tour.querySelector('.dive').hidden"); i++) await next();
    const from = await js("step()");
    await js("tour.querySelector('.dive').click()");
    for (let i = 0; i < 12; i++) {
      let ok = false;
      for (let t = 0; t < 40 && !ok; t++) { ok = await js(`step().startsWith('${group.replaceAll("'", "")}: ') && ${marked}.some((one) => !tour.contains(one))`); if (!ok) await wait(100); }
      if (!ok) missed.push(await js("step()"));
      if (!await next()) break;
    }
    await js("button('Back to Tour').click()"); await wait(300);
    if (await js("!tour.isConnected || tour.hidden")) { missed.push(`${group} ended the tour`); break; }
    check(`${group} goes deeper, and comes back after ${from}`, await js("!step().includes(':')"));
  }
  check("each deeper step outlines what it is about", !missed.length, missed.join());
  await js("window.jump = tour.querySelector('select'); jump.value = 'Planning'; jump.dispatchEvent(new Event('change')); true");
  await same("a group can be jumped to", "step() + location.hash", "Plan Work#planning");
  await js("const back = tour.querySelector('select'); back.value = 'Dashboard'; back.dispatchEvent(new Event('change')); true");
  for (let i = 0; i < 5; i++) await press("j");
  await until("the full context can be closed by itself, and the tour stays", "step() === 'View Full Context' && document.querySelector('#context').open");
  await press("x");
  await until("on the page", "!document.querySelector('#context').open && !tour.hidden && tour.closest('dialog') === null");
  await js("jump = tour.querySelector('select'); jump.value = 'Planning'; jump.dispatchEvent(new Event('change')); true");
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
  await js("window.count = box.querySelectorAll('[data-setup]').length; window.pick = document.querySelector('#setup-pick'); window.create = () => pick.querySelector('.calls button'); window.ticks = () => [...pick.querySelectorAll('.branches input')]; true");
  await until("each branch of a repo shows what it lacks", "[...box.querySelectorAll('.repos h4')].map((h) => h.textContent).join() === 'main,release/2.x'");
  await js("box.querySelector('.repos h4').scrollIntoView({block: 'center'})"); await wait(300); await shot("start-repos");
  await js("[...box.querySelectorAll('.repos > li')].find((li) => li.querySelector('h4')).querySelector('[data-setup]').click()");
  await until("Make Setup Ticket lists the branches, with the default one and those in Settings picked", "pick.open && ticks().map((one) => `${one.value}:${one.checked}`).join() === 'main:true,release/2.x:true' && !create().disabled && pick.querySelectorAll('.lacks').length === 2"); await shot("setup-pick");
  await same("learning the repo too is offered, and not picked", "pick.querySelector('.also input').checked", false);
  await js("ticks()[0].click()");
  await until("only picked branches are looked at", "pick.querySelectorAll('.lacks').length === 1 && !create().disabled");
  await js("ticks()[1].click()");
  await until("with none picked no ticket can be made", "create().disabled && pick.querySelector('[role=status]').textContent === 'Pick a branch.'");
  await js("ticks()[0].click()");
  await until("a branch can be picked again", "!create().disabled");
  await js("ticks()[1].click()");
  await until("and the other", "pick.querySelectorAll('.lacks').length === 2 && !create().disabled");
  await js("ticks()[0].click(); ticks()[1].click()");
  await until("two quick clicks both count", "ticks().every((one) => !one.checked) && create().disabled && pick.querySelector('[role=status]').textContent === 'Pick a branch.'");
  await js("ticks()[0].click(); ticks()[1].click()");
  await until("and so do two more", "pick.querySelectorAll('.lacks').length === 2 && ticks().every((one) => one.checked) && !create().disabled");
  await send("Emulation.setDeviceMetricsOverride", {width: 390, height: 844, deviceScaleFactor: 1, mobile: true}); await wait(500);
  await same("the pop-up fits a phone", "pick.scrollWidth <= pick.clientWidth && pick.getBoundingClientRect().right <= 390", true); await shot("setup-pick-phone");
  await js("pick.querySelector('[data-close]').click(); box.querySelector('.repos h4').scrollIntoView({block: 'start'})"); await wait(500); await shot("start-repos-phone");
  await same("the repos fit a phone", "document.documentElement.scrollWidth <= 390", true);
  await js("[...box.querySelectorAll('.repos > li')].find((li) => li.querySelector('h4')).querySelector('[data-setup]').click()");
  await until("the pop-up opens again", "pick.open && !create().disabled");
  await js("pick.querySelector('.also input').click(); window.sent = []; const real = window.fetch; window.fetch = (...words) => { sent.push(new URLSearchParams(words[1]?.body).get('line') ?? ''); return real(...words); }; true");
  await send("Emulation.clearDeviceMetricsOverride"); await wait(300);
  await press("m");
  await until("a setup ticket is made, and not offered again", "!pick.open && /^Made SIM-/.test(box.querySelector('.mine [role=status]').textContent) && box.querySelectorAll('[data-setup]').length === count - 1 && box.querySelector('.all').textContent.includes('Being Set Up')", 15000); await shot("start-made");
  await same("with the box ticked, it asks for learning too", "sent.some((one) => one.startsWith('new ') && one.includes('learn-project/SKILL.md'))", true);
  await js("window.lesson = document.querySelector('#learn-pick'); window.makeLearn = () => lesson.querySelector('.calls button'); window.learnable = () => [...lesson.querySelectorAll('.branches input')]; box.querySelector('[data-learn]').scrollIntoView({block: 'center'}); true"); await shot("start-learn");
  await same("only a repo that is set up can be learned", "[...box.querySelectorAll('[data-learn]')].map((one) => `${one.dataset.learn}: ${one.textContent}`).join()", "reports: Refresh What Was Learned,search: Learn This Repo");
  await js("box.querySelector('[data-learn=reports]').click()");
  await until("a learned repo is refreshed", "lesson.open && !makeLearn().disabled && lesson.querySelector('h2').textContent === 'Refresh What Was Learned' && makeLearn().textContent.startsWith('Make Refresh Ticket')"); await shot("learn-refresh");
  await js("lesson.querySelector('[data-close]').click(); box.querySelector('[data-learn=search]').click()");
  await until("the pop-up picks it, and the others have to be set up first", "lesson.open && !makeLearn().disabled && learnable().filter((one) => one.checked).map((one) => one.value).join() === 'search' && learnable().filter((one) => one.disabled).length === learnable().length - 2 && learnable().length > 3 && lesson.querySelector('h2').textContent === 'Learn'"); await shot("learn-pick");
  await js("learnable()[0].click()");
  await until("with none picked no ticket can be made", "makeLearn().disabled && lesson.querySelector('[role=status]').textContent === 'Pick a repo.'");
  await js("learnable()[0].click()");
  await until("it can be picked again", "!makeLearn().disabled");
  await send("Emulation.setDeviceMetricsOverride", {width: 390, height: 844, deviceScaleFactor: 1, mobile: true}); await wait(500);
  await same("the learning pop-up fits a phone", "lesson.scrollWidth <= lesson.clientWidth && lesson.getBoundingClientRect().right <= 390", true); await shot("learn-pick-phone");
  await send("Emulation.clearDeviceMetricsOverride"); await wait(300);
  await press("m");
  await until("a learning ticket is made, and not offered again", "!lesson.open && /^Made SIM-/.test(box.querySelector('.mine [role=status]').textContent) && !box.querySelector('[data-learn=search]') && / learns it\\./.test(box.querySelector('.all').textContent)", 15000); await shot("start-learning");
  await js("location.hash = 'settings'; true");
  await until("Settings shows the branches", "Boolean(document.querySelector('#settings [name=\"code.targets\"]')?.value.includes('billing: main, release/2.x'))");
  await js("document.querySelectorAll('#settings .head[aria-expanded=false]').forEach((head) => head.click()); document.querySelector('#settings [data-name=\"code.targets\"]').scrollIntoView(); true"); await wait(500); await shot("settings-branches");
  await js("location.hash = 'start'; true"); await wait(500);
  await send("Emulation.setDeviceMetricsOverride", {width: 390, height: 844, deviceScaleFactor: 1, mobile: true}); await wait(500);
  await same("it fits a phone", "document.documentElement.scrollWidth <= 390", true); await shot("start-phone");
  check("no script errors", !problems.some((p) => !/favicon|404/.test(p)), problems.join("\n"));
}, {longest: 240});
