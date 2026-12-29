// The Environment Health page: its cards, charts, list and drop-downs, Check Now, and a ticket made from a problem.
import {drive, wait} from "../page.mjs";

await drive(() => ["factory.board_sim", "--limits", "requests", "--no-open", "--port", "0", "--pace", "4", "--tickets", "5"], async ({js, check, until, same, press, send, shot, problems}) => {
  await js(`window.page = document.querySelector("#environments"); window.shown = () => [...page.querySelectorAll("[data-row]")].filter((r) => r.offsetHeight);
    window.pick = (label, value) => { const s = page.querySelector("[aria-label=" + label + "]"); s.value = value; s.dispatchEvent(new Event("input", {bubbles: true})); return true; }`);
  await js("document.querySelector('[data-page=environments]').click()");
  await until("both environments are listed", "page.querySelectorAll('article').length === 2 && shown().length === 20");
  await same("problems come first", "shown()[0].dataset.status", "bad");
  await same("what AWS refused is no problem of the environment", "[...page.querySelectorAll('tr[data-status=unknown]')].every((r) => /AccessDenied|ExpiredToken/.test(r.textContent))", true);
  await js("pick('Environment', 'Ops')"); await same("Environment leaves one", "new Set(shown().map((r) => r.dataset.environment)).size", 1);
  await js("pick('State', 'bad')"); await same("both drop-downs count", "shown().every((r) => r.dataset.status === 'bad' && r.dataset.environment === 'Ops')", true);
  await js("pick('Environment', ''); pick('State', '')");
  await js("document.activeElement.blur()"); await press("c");
  await until("C looks again", "/^(Checking|A look is running)/.test(page.querySelector('[role=status]').textContent)");
  await same("both environments share a chart, with their names", "[...page.querySelector('[data-window=\"6\"] figure').querySelectorAll('.legend li')].map((l) => l.textContent.split(' ')[0]).join()", "Test,Ops");
  await same("what changed is there", "page.querySelectorAll('.changes li').length > 4", true);
  await js("window.svg = page.querySelector('[data-window=\"6\"] svg'); svg.scrollIntoView({block: 'center'}); window.r = svg.getBoundingClientRect(); svg.dispatchEvent(new PointerEvent('pointermove', {bubbles: true, clientX: r.left + r.width / 2, clientY: r.top + 20})); true");
  await same("pointing at a chart shows both numbers", "page.querySelectorAll('.at div div').length", 2); await shot("environments-chart");
  await js("pick('Numbers', '24')"); await same("the numbers of a whole day can be shown", "[...page.querySelectorAll('section[data-window]')].filter((s) => s.offsetHeight).map((s) => s.dataset.window).join()", "24"); await js("pick('Numbers', '6')");
  await js("pick('Service', 'EC2'); pick('Environment', 'Ops')"); await same("Service and Environment count for the list, cards and changes", "[shown().every((r) => r.dataset.service === 'EC2'), shown().length, [...page.querySelectorAll('article')].filter((a) => a.offsetHeight).length].join()", "true,3,1"); await js("pick('Service', ''); pick('Environment', ''); scrollTo(0, 0)");
  await wait(400); await shot("environments");
  await same("nothing is wider than the page", "document.documentElement.scrollWidth <= innerWidth", true);
  await send("Emulation.setDeviceMetricsOverride", {width: 390, height: 800, deviceScaleFactor: 1, mobile: true}); await wait(300);
  await same("nor on a phone", "document.documentElement.scrollWidth <= innerWidth", true); await shot("environments-phone");
  await send("Emulation.clearDeviceMetricsOverride");
  await js("page.querySelector('[data-ticket]').click()");
  await until("Make Ticket opens the form, filled in", `(() => { const box = document.querySelector("#new-ticket"), f = box.querySelector("form").elements;
    return box.open && f.repo.value === "portal" && f.title.value.includes(": ") && f.done.value.includes("as OK"); })()`);
  check("no script errors", !problems.some((p) => !/favicon|404/.test(p)), problems.join("\n"));
}, {longest: 120});
