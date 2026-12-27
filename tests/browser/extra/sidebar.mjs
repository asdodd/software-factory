// The sidebar's drop-downs, what sits at its bottom, and the hot keys of the page that is open.
import {drive, wait} from "../page.mjs";

await drive(() => ["factory.board_sim", "--limits", "requests", "--no-open", "--port", "0", "--pace", "4", "--tickets", "5"], async ({js, check, until, same, press, send, shot, problems}) => {
  const setUp = `window.group = (name) => document.querySelector('[data-group="' + name + '"]'); window.head = (name) => group(name).querySelector("[data-fold]");
    window.seen = (page) => Boolean(document.querySelector("nav [data-page=" + page + "]").getClientRects().length);
    window.keys = () => [...document.querySelectorAll("#keys section")].filter((s) => s.offsetHeight).map((s) => s.innerText).join("\\n");
    window.hand = (name) => head(name).dispatchEvent(new MouseEvent("click", {bubbles: true, detail: 1})); window.on = () => document.activeElement.textContent; true`;
  await js(setUp); await js("document.querySelector('[data-toggle]').click()"); await wait(300);
  await same("tickets start open, reports and settings shut", "[seen('ready'), seen('todos'), seen('environments'), seen('fixes'), seen('activity'), seen('settings')].join()", "true,true,true,true,false,false");
  await same("each drop-down has a key, and none of its pages", "[...document.querySelectorAll('nav [data-hot]')].map((b) => b.dataset.hot).join() + document.querySelectorAll('.group > div [data-hot]').length", "B,1,2,3,4,5,60");
  await press("g"); await same("G does nothing", "document.querySelectorAll('dialog[open]').length + location.hash", "0");
  await same("the reports have their name", "head('Factory Reports').textContent.trim()", "Factory Reports"); await shot("sidebar-names");
  await js("hand('Factory Reports')"); await until("its first page opens", "location.hash === '#activity'");
  for (const page of await js("[...group('Factory Reports').querySelectorAll('[data-page]')].map((b) => b.dataset.page)")) {
    await js(`document.querySelector('nav [data-page=${page}]').click()`);
    await until(`${page} opens`, `location.hash === '#${page}' && !document.getElementById('${page}').hidden`);
  }
  await js("hand('Factory Reports')"); await js("document.querySelector('nav [data-page=board]').click()");
  await same("the bottom is one drop-down", "[...document.querySelectorAll('.foot .group > div span')].map((s) => s.textContent).join()", "Settings,Pick Features,Getting Started,Model Usage,Factory Issues,Hot Keys");
  await press("4"); await until("its key opens a drop-down at its first page", "location.hash === '#environments' && seen('environments') && on() === 'Environment Health'"); await shot("sidebar-choosing");
  await press("ArrowDown"); await until("down goes to the next page", "location.hash === '#fixes' && !document.querySelector('#fixes').hidden && on() === 'Suggested Fixes'");
  await press("ArrowUp"); await press("ArrowUp"); await until("up goes back, and stops at the first", "location.hash === '#environments' && on() === 'Environment Health'");
  await press("5"); await until("the next key opens the reports", "location.hash === '#activity' && seen('activity') && on() === 'Activity'");
  await press("2"); await until("another key goes to another drop-down", "location.hash === '#ready' && on() === 'Up Next' && document.querySelectorAll('#ready tbody tr').length === 2");
  await press("Enter"); await press("ArrowDown"); await until("Enter goes into the page, where the arrows are the page's", "location.hash === '#ready' && document.querySelector('#ready tbody tr[aria-selected=true]')");
  await press("6"); await until("the last one starts at Settings", "location.hash === '#settings' && on() === 'Settings'");
  await press("ArrowDown"); await same("what opens a popup is only selected", "on() + location.hash + document.querySelectorAll('dialog[open]').length", "Pick Features#settings0");
  await press("Enter"); await until("until Enter", "document.querySelector('#features').open"); await press("x"); await until("and X closes it", "!document.querySelector('#features').open");
  await js("hand('Tickets')"); await same("a click on an open one shuts it", "[seen('ready'), head('Tickets').getAttribute('aria-expanded')].join()", "false,false");
  await js("hand('Tickets')"); await until("and on a shut one goes to its first page", "seen('ready') && location.hash === '#ready' && on() === 'Up Next'");
  await js("document.querySelector('nav [data-keys]').click()"); await until("the keys name the page", "document.querySelector('#keys h2').textContent === 'Hot Keys on Up Next'");
  check("with its own keys and those for everywhere, not the dashboard's", await js("/New Ticket/.test(keys()) && /Everywhere/.test(keys()) && !/Take Back|Full Context|Task Ideas/.test(keys())"), await js("keys()")); await shot("keys-ready");
  await press("x"); await press("1"); await js("document.querySelector('nav [data-keys]').click()");
  await until("the dashboard has its own", "/Take Back/.test(keys()) && /Full Context/.test(keys()) && !/New Ticket/.test(keys())");
  await press("x"); await js("hand('Tickets')");
  await send("Page.reload"); await wait(1500); await js(setUp);
  await same("a reload remembers what is open and shut", "[seen('ready'), seen('activity')].join()", "false,true");
  await js(`localStorage.setItem("folded", '["Reports"]')`); await send("Page.reload"); await wait(1500); await js(setUp);
  await same("a remembered Reports shuts Factory Reports", "[seen('activity'), seen('settings')].join()", "false,true");
  await send("Emulation.setDeviceMetricsOverride", {width: 1200, height: 420, deviceScaleFactor: 1, mobile: false}); await js("hand('Tickets')"); await wait(200);
  await same("in a low window the pages scroll and the bottom stays", "(() => { const p = document.querySelector('nav .pages'), f = document.querySelector('.foot').getBoundingClientRect(); return p.scrollHeight > p.clientHeight && f.bottom <= innerHeight; })()", true);
  await send("Emulation.clearDeviceMetricsOverride"); await js("document.querySelector('[data-toggle]').click()"); await wait(300); await shot("sidebar-icons");
  check("no script errors", !problems.some((p) => !/favicon|404/.test(p)), problems.join("\n"));
});
