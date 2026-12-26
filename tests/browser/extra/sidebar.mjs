// The sidebar's drop-downs, what sits at its bottom, and the hot keys of the page that is open.
import {drive, wait} from "../page.mjs";

await drive(() => ["factory.board_sim", "--limits", "requests", "--no-open", "--port", "0", "--pace", "4", "--tickets", "5"], async ({js, check, until, same, press, send, shot, problems}) => {
  const setUp = `window.group = (name) => document.querySelector("[data-group=" + name + "]"); window.head = (name) => group(name).querySelector("[data-fold]");
    window.seen = (page) => Boolean(document.querySelector("nav [data-page=" + page + "]").getClientRects().length);
    window.keys = () => [...document.querySelectorAll("#keys section")].filter((s) => s.offsetHeight).map((s) => s.innerText).join("\\n"); true`;
  await js(setUp); await js("document.querySelector('[data-toggle]').click()"); await wait(300);
  await same("tickets start open and reports shut", "[seen('ready'), seen('todos'), seen('activity')].join()", "true,true,false");
  await same("the bottom ends with usage, issues and the keys", "[...document.querySelectorAll('.foot button span')].slice(-3).map((s) => s.textContent).join()", "Model Usage,Factory Issues,Hot Keys");
  await same("each number is on one page", "(() => { const k = [...document.querySelectorAll('nav [data-page]')].map((b) => b.dataset.hot); return k.length === new Set(k).size && k.every(Boolean) && k[0] === '1'; })()", true);
  await shot("sidebar-groups");
  await js("head('Tickets').click()"); await same("a click shuts a drop-down", "[seen('ready'), head('Tickets').getAttribute('aria-expanded')].join()", "false,false");
  await js("document.activeElement.blur()"); await press("2");
  await until("a page's number works while its drop-down is shut, and opens it", "location.hash === '#ready' && seen('ready')");
  await press("?"); await until("the keys name the page", "document.querySelector('#keys h2').textContent === 'Hot Keys on Up Next'");
  check("with its own keys and those for everywhere, not the dashboard's", await js("/New Ticket/.test(keys()) && /Everywhere/.test(keys()) && !/Take Back|Full Context|Task Ideas/.test(keys())"), await js("keys()")); await shot("keys-ready");
  await press("x"); await press("1"); await press("?");
  await until("the dashboard has its own", "/Take Back/.test(keys()) && /Full Context/.test(keys()) && !/New Ticket/.test(keys())");
  await press("x"); await js("head('Reports').click()");
  await send("Page.reload"); await wait(1500); await js(setUp);
  await same("a reload remembers what is open and shut", "[seen('ready'), seen('activity')].join()", "false,true");
  await send("Emulation.setDeviceMetricsOverride", {width: 1200, height: 420, deviceScaleFactor: 1, mobile: false}); await js("head('Tickets').click()"); await wait(200);
  await same("in a low window the pages scroll and the bottom stays", "(() => { const p = document.querySelector('nav .pages'), f = document.querySelector('.foot').getBoundingClientRect(); return p.scrollHeight > p.clientHeight && f.bottom <= innerHeight; })()", true);
  await send("Emulation.clearDeviceMetricsOverride"); await js("document.querySelector('[data-toggle]').click()"); await wait(300); await shot("sidebar-icons");
  check("no script errors", !problems.some((p) => !/favicon|404/.test(p)), problems.join("\n"));
});
