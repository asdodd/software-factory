// The sidebar's drop-downs, what sits at its bottom, and the hot keys of the page that is open.
import {drive, wait} from "../page.mjs";

await drive(() => ["factory.board_sim", "--limits", "requests", "--no-open", "--port", "0", "--pace", "4", "--tickets", "5"], async ({js, check, until, same, press, send, shot, problems}) => {
  const setUp = `window.group = (name) => document.querySelector('[data-group="' + name + '"]'); window.head = (name) => group(name).querySelector("[data-fold]");
    window.seen = (page) => Boolean(document.querySelector("nav [data-page=" + page + "]").getClientRects().length);
    window.keys = () => [...document.querySelectorAll("#keys section")].filter((s) => s.offsetHeight).map((s) => s.innerText).join("\\n");
    window.hand = (name) => head(name).dispatchEvent(new MouseEvent("click", {bubbles: true, detail: 1})); window.on = () => document.activeElement.textContent; true`;
  await js(setUp); await js("document.querySelector('[data-toggle]').click()"); await wait(300);
  await same("tickets start open, reports and settings shut", "[seen('ready'), seen('todos'), seen('environments'), seen('fixes'), seen('activity'), seen('settings')].join()", "true,true,true,true,false,false");
  await same("each drop-down has a key, and none of its pages", "[...document.querySelectorAll('nav [data-hot]')].map((b) => b.dataset.hot).join() + document.querySelectorAll('.group > div [data-hot]').length", "B,1,2,3,4,5,6,?0");
  await press("g"); await same("G does nothing", "document.querySelectorAll('dialog[open]').length + location.hash", "0");
  await same("the reports have their name", "head('Factory Reports').textContent.trim()", "Factory Reports"); await shot("sidebar-names");
  await js("hand('Factory Reports')"); await until("its first page opens", "location.hash === '#activity'");
  for (const page of await js("[...group('Factory Reports').querySelectorAll('[data-page]')].map((b) => b.dataset.page)")) {
    await js(`document.querySelector('nav [data-page=${page}]').click()`);
    await until(`${page} opens`, `location.hash === '#${page}' && !document.getElementById('${page}').hidden`);
  }
  await js("hand('Factory Reports')"); await js("document.querySelector('nav [data-page=board]').click()");
  await same("the bottom is one drop-down", "[...document.querySelectorAll('.foot .group > div span')].map((s) => s.textContent).join()", "Settings,Pick Features,Getting Started,Model Usage,Factory Issues");
  await same("and Hot Keys is a tab by itself at the very bottom", "[...document.querySelectorAll('nav button')].at(-1).textContent + document.querySelector('nav > [data-keys]').nextElementSibling.className", "Hot Keysversion");
  await press("4"); await until("its key opens a drop-down at its first page", "location.hash === '#environments' && seen('environments') && on() === 'Environment Health'"); await shot("sidebar-choosing");
  await press("ArrowDown"); await until("down goes to the next page", "location.hash === '#fixes' && !document.querySelector('#fixes').hidden && on() === 'Suggested Fixes'");
  await press("ArrowUp"); await until("up goes back", "location.hash === '#environments' && on() === 'Environment Health'");
  await press("5"); await until("the next key opens the reports", "location.hash === '#activity' && seen('activity') && on() === 'Activity'");
  await press("2"); await until("another key goes to another drop-down", "location.hash === '#ready' && on() === 'Up Next' && document.querySelectorAll('#ready tbody tr').length === 2");
  await press("Enter"); await press("ArrowDown"); await until("Enter goes into the page, where the arrows are the page's", "location.hash === '#ready' && document.querySelector('#ready tbody tr[aria-selected=true]')");
  await press("6"); await until("the last one starts at Settings", "location.hash === '#settings' && on() === 'Settings'");
  await press("ArrowDown"); await until("down opens Pick Features like every page", "location.hash === '#features' && !document.querySelector('#features').hidden && on() === 'Pick Features'");
  await press("ArrowDown"); await until("and then Getting Started", "location.hash === '#start' && !document.querySelector('#start').hidden && on() === 'Getting Started'");
  await press("ArrowDown"); await press("ArrowDown"); await press("ArrowDown"); await same("Hot Keys is only selected", "on() + location.hash + document.querySelectorAll('dialog[open]').length", "Hot Keys#issues0");
  await press("Enter"); await until("until Enter", "document.querySelector('#keys').open"); await press("x"); await until("and X closes it", "!document.querySelector('#keys').open");
  await same("walking through Settings shut the drop-down it was not in", "[seen('ready'), seen('settings')].join()", "false,true");
  await js("hand('Tickets')"); await js("hand('Tickets')"); await same("a click on an open one shuts it", "[seen('ready'), head('Tickets').getAttribute('aria-expanded')].join()", "false,false");
  await js("hand('Tickets')"); await until("and on a shut one goes to its first page", "seen('ready') && location.hash === '#ready' && on() === 'Up Next'");
  await js("document.querySelector('nav [data-keys]').click()"); await until("the keys name the page", "document.querySelector('#keys h2').textContent === 'Hot Keys on Up Next'");
  check("with its own keys and those for everywhere, not the dashboard's", await js("/Makes a new ticket/.test(keys()) && /Everywhere/.test(keys()) && !/Takes the ticket back|full context|Shows task ideas/.test(keys())"), await js("keys()")); await shot("keys-ready");
  await press("x"); await press("1"); await js("document.querySelector('nav [data-keys]').click()");
  await until("the dashboard has its own", "/Takes the ticket back/.test(keys()) && /full context/.test(keys()) && !/Makes a new ticket/.test(keys())");
  await press("x"); await js("hand('Tickets')");
  const step = async (key) => { await press(key); await wait(80); };
  const open = () => js("[...document.querySelectorAll('nav [data-fold][aria-expanded=true]')].map((b) => b.textContent.trim()).join()");
  const names = await js("[...document.querySelectorAll('nav .pages button:not([data-fold]), nav .foot button:not([data-fold]), nav > [data-keys]')].map((b) => b.textContent)");
  await send("Page.reload"); await wait(1500); await js(setUp);
  await js("location.hash = 'board'"); await wait(200); await step("ArrowLeft");
  await same("left from a page goes to its tab in the sidebar", "on() + document.activeElement.matches('nav button:focus-visible')", "Dashboardtrue");
  for (const [key, expected] of [["ArrowDown", names], ["ArrowUp", [...names].reverse()]]) {
    const seenOn = [await js("on()")]; const counts = [];
    for (let i = 1; i < names.length; i++) {
      await step(key); seenOn.push(await js("on()")); counts.push((await open()).split(",").length);
    }
    await step(key);
    check(`${key} visits every page once, in order`, seenOn.join() === expected.join(), seenOn.join());
    check(`${key} keeps one drop-down open`, counts.every((n) => n === 1), counts.join());
    await same(`${key} stops at the end`, "on()", expected.at(-1));
    await same("the focus is in view", "(() => { const b = document.activeElement.getBoundingClientRect(), box = document.activeElement.closest('.pages, .foot, nav').getBoundingClientRect(); return b.top >= box.top - 1 && b.bottom <= box.bottom + 1; })()", true);
    if (key === "ArrowDown") await shot("sidebar-foot");
  }
  await step("Enter"); await same("Enter goes back into the page", "document.activeElement.tagName + location.hash", "BODY#board");
  await js("hand('Factory Reports')"); await js("hand('Settings & Help'); document.activeElement.blur()"); await until("a page of another drop-down is open", "location.hash === '#settings'");
  await until("which shuts the first", "['Factory Reports', 'Settings & Help'].map((n) => head(n).getAttribute('aria-expanded')).join() === 'false,true'");
  await js("document.querySelector('nav [data-page=models]').dispatchEvent(new MouseEvent('click', {bubbles: true, detail: 1}))");
  await until("a click on a page opens it", "location.hash === '#models' && on() === 'Model Usage'"); await step("ArrowUp");
  await until("and the arrows go on from there", "location.hash === '#start' && on() === 'Getting Started'");
  await js("document.querySelector('nav [data-page=board]').dispatchEvent(new MouseEvent('click', {bubbles: true, detail: 1}))"); await step("ArrowDown");
  await until("from the dashboard too", "location.hash === '#ready' && on() === 'Up Next'");
  await js("hand('Settings & Help')"); await until("back to Settings", "location.hash === '#settings'"); await js("document.activeElement.blur()");
  await step("ArrowLeft"); const after = [await open()];
  for (const key of ["ArrowUp", "ArrowDown"]) for (let i = 1; i < names.length; i++) { await step(key); after.push(await open()); }
  check("a walk keeps only its own drop-down open, also one opened by mouse", after.every((o) => o && !o.includes(",")), after.join(" | "));
  const walked = await open(); await send("Page.reload"); await wait(1500); await js(setUp);
  await same("a reload keeps what a walk left open", "[...document.querySelectorAll('nav [data-fold][aria-expanded=true]')].map((b) => b.textContent.trim()).join()", walked);
  await step("ArrowLeft");
  for (let i = 0; i < names.length && await js("on() !== 'Settings'"); i++) await step("ArrowUp");
  await step("ArrowRight"); await js("document.querySelector('#filter').focus()"); await send("Input.insertText", {text: "abc"}); await step("ArrowLeft");
  await same("left in a text box moves the cursor and nothing else", "[document.activeElement.id, document.activeElement.selectionStart, location.hash].join()", "filter,2,#settings");
  await js("document.activeElement.value = ''; document.activeElement.blur()"); await js("localStorage.removeItem('folded')");
  await send("Page.reload"); await wait(1500); await js(setUp);
  await js("hand('Factory Reports')"); await js("hand('Factory Reports')"); await js("hand('Factory Reports')"); await js("hand('Tickets')"); await js("document.querySelector('nav [data-page=board]').click()");
  await send("Page.reload"); await wait(1500); await js(setUp);
  await same("a reload remembers what is open and shut", "[seen('ready'), seen('activity')].join()", "true,false");
  await js(`localStorage.setItem("folded", '["Reports"]')`); await send("Page.reload"); await wait(1500); await js(setUp);
  await same("a remembered Reports shuts Factory Reports", "[seen('activity'), seen('settings')].join()", "false,true");
  await send("Emulation.setDeviceMetricsOverride", {width: 1200, height: 420, deviceScaleFactor: 1, mobile: false}); await js("hand('Tickets')"); await wait(200);
  await same("in a low window the pages scroll and the bottom stays", "(() => { const p = document.querySelector('nav .pages'), f = document.querySelector('.foot').getBoundingClientRect(); return p.scrollHeight > p.clientHeight && f.bottom <= innerHeight; })()", true);
  await send("Emulation.clearDeviceMetricsOverride"); await js("document.querySelector('[data-toggle]').click()"); await wait(300); await shot("sidebar-icons");
  await send("Emulation.setDeviceMetricsOverride", {width: 390, height: 800, deviceScaleFactor: 1, mobile: true}); await js("location.hash = 'done'; document.activeElement.blur()"); await wait(400);
  const sideways = "[...document.querySelectorAll('#done, html')].reduce((sum, n) => sum + n.scrollLeft, 0)";
  await js("document.querySelector('#done').scrollLeft = 120; scrollTo(document.querySelector('#done').scrollLeft ? 0 : 120, 0)"); await wait(200);
  await same("a table on a phone is scrolled sideways", `${sideways} > 0`, true);
  await press("ArrowLeft"); await wait(400); await same("left scrolls it back first", `[${sideways} < 120, document.activeElement.tagName].join()`, "true,BODY");
  for (let i = 0; i < 9 && await js(`${sideways} > 0`); i++) { await press("ArrowLeft"); await wait(400); }
  await press("ArrowLeft"); await same("and then goes to the sidebar", "document.activeElement.textContent", "Completed Tickets"); await send("Emulation.setEmulatedMedia", {features: [{name: "prefers-color-scheme", value: "light"}]}); await shot("sidebar-phone");
  await send("Emulation.setEmulatedMedia", {features: [{name: "prefers-color-scheme", value: "dark"}]}); await shot("sidebar-phone-dark");
  await send("Emulation.clearDeviceMetricsOverride"); await js("document.querySelector('[data-toggle]').click()"); await wait(400); await press("ArrowUp"); await wait(300); await shot("sidebar-dark-wide");
  await send("Emulation.setEmulatedMedia", {features: [{name: "prefers-color-scheme", value: "light"}]}); await shot("sidebar-light-wide");
  await js("document.querySelector('[data-toggle]').click()"); await wait(300);
  check("no script errors", !problems.some((p) => !/favicon|404/.test(p)), problems.join("\n"));
});
