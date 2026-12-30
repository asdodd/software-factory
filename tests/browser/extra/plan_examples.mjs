// Without a plan both Planning pages show made-up examples that say so and can't be changed. A first plan replaces them.
import {drive, wait} from "../page.mjs";

await drive(() => ["factory.board_sim", "--no-plans", "--limits", "requests", "--no-open", "--port", "0", "--tickets", "5"], async ({send, js, check, until, same, press, shot, problems}) => {
  await js(`window.sent = []; const real = window.fetch; window.fetch = (...words) => {
      const line = new URLSearchParams(words[1]?.body).get("line") ?? ""; if (line.startsWith("plan ")) sent.push(line); return real(...words); };
    window.at = (id) => document.querySelector("#" + id); window.seen = (node) => Boolean(node?.getClientRects().length);
    window.boxes = (id) => [...at(id).querySelectorAll(".plan-box")];
    window.names = (id) => [...at(id).querySelectorAll("[name=plan] option")].map((one) => one.textContent).join();
    window.pick = (id, n) => { const s = at(id).querySelector("[name=plan]"); s.selectedIndex = n; s.dispatchEvent(new Event("input", {bubbles: true})); }; true`);
  await js("location.hash = 'execute'; true");
  await until("Execute Plan shows a running example", "boxes('execute').length === 6 && /^2 of 6 merged/.test(at('execute').querySelector('.far p').textContent)");
  await same("with a warning", "seen(at('execute').querySelector('.sample')) && at('execute').querySelector('.sample').textContent.includes('made up')", true);
  await same("its tickets are at different points", "new Set(boxes('execute').map((one) => one.dataset.kind)).size", 4);
  await same("it can't be started or paused", "seen(at('execute').querySelector('[data-go]'))", false);
  await shot("example-execute");
  await js("location.hash = 'planning'; true");
  await until("Plan Work shows one that isn't started", "boxes('planning').length === 4 && names('planning') === 'Example: Online Booking,Example: Appointment Reminders'");
  await same("with the warning", "seen(at('planning').querySelector('.sample'))", true);
  await shot("example-planning");
  await js("window.first = boxes('planning')[0]; window.r = first.getBoundingClientRect(); window.where = first.style.left; true");
  const {x, y} = await js("({x: r.left + 20, y: r.top + 20})"), mouse = (type, dx = 0) => send("Input.dispatchMouseEvent", {type, x: x + dx, y, button: "left", buttons: 1, clickCount: 1});
  await mouse("mousePressed"); await mouse("mouseMoved", 60); await mouse("mouseMoved", 90); await mouse("mouseReleased", 90);
  await same("a ticket can be looked at, not moved", "first.style.left === where && at('planning').querySelector('form [name=title]').value === 'Find the appointments of tomorrow'", true);
  await same("nor edited", "[...at('planning').querySelectorAll('form :is(input, textarea, select)')].every((one) => one.disabled)", true);
  await press("Delete"); await press("a"); await press("p");
  await same("the keys change nothing", "boxes('planning').length", 4);
  await press("o"); await until("Open shows the ticket", "at('plan-view').open && at('plan-view').querySelector('[name=title]') !== null");
  await same("without a text box to type in", "[...at('plan-view').querySelectorAll('input, textarea, select')].filter(seen).filter((one) => !one.disabled).length", 0);
  await js("at('plan-view').close(); true"); await press("r");
  await until("Open Project draws its diagram", "Boolean(at('plan-view').querySelector('.dg-box svg'))"); await shot("example-project");
  await js("at('plan-view').close(); pick('planning', 0); true"); await wait(400);
  await until("the other example can be picked", "boxes('planning').length === 6");
  await send("Emulation.setDeviceMetricsOverride", {width: 390, height: 844, deviceScaleFactor: 1, mobile: true});
  await same("it fits a phone", "document.documentElement.scrollWidth <= 390", true); await shot("example-phone");
  await send("Emulation.clearDeviceMetricsOverride");
  await wait(900);
  await same("nothing was sent", "sent.join()", "");
  await same("and no example is remembered as the last plan", "localStorage.getItem('plan')", null);
  await press("n"); await press("e");
  await until("a first plan replaces them", "names('planning') === 'Plan 1' && !seen(at('planning').querySelector('.sample')) && boxes('planning').length === 0");
  await same("and can be changed", "at('planning').querySelector('form [name=name]').disabled", false);
  await js("location.hash = 'execute'; true");
  await until("on Execute Plan too", "names('execute') === 'Plan 1' && !seen(at('execute').querySelector('.sample'))");
  check("no errors on the page", !problems.length, problems.join("; "));
});
