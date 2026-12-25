// The Environments page: what it lists, its drop-downs, Check Now, and a ticket made from a problem.
import {drive, wait} from "../page.mjs";

await drive(() => ["factory.board_sim", "--limits", "requests", "--no-open", "--port", "0", "--pace", "4", "--tickets", "5"], async ({js, check, until, same, press, send, shot, problems}) => {
  await js(`window.page = document.querySelector("#environments"); window.shown = () => [...page.querySelectorAll("[data-row]")].filter((r) => r.offsetHeight);
    window.pick = (label, value) => { const s = page.querySelector("[aria-label=" + label + "]"); s.value = value; s.dispatchEvent(new Event("input", {bubbles: true})); return true; }`);
  await js("document.querySelector('[data-page=environments]').click()");
  await until("both environments are listed", "page.querySelectorAll('h3').length === 2 && shown().length === 20");
  await same("problems come first", "shown()[0].dataset.status", "bad");
  await same("what AWS refused is no problem of the environment", "[...page.querySelectorAll('[data-status=unknown]')].every((r) => r.textContent.includes('AccessDenied'))", true);
  await js("pick('Environment', 'Ops')"); await same("Environment leaves one", "new Set(shown().map((r) => r.dataset.environment)).size", 1);
  await js("pick('State', 'bad')"); await same("both drop-downs count", "shown().every((r) => r.dataset.status === 'bad' && r.dataset.environment === 'Ops')", true);
  await js("pick('Environment', ''); pick('State', '')");
  await js("document.activeElement.blur()"); await press("c");
  await until("C looks again", "/^(Checking|A look is running)/.test(page.querySelector('[role=status]').textContent)");
  await until("the numbers get a line once there are a few", "page.querySelectorAll('svg polyline').length >= 2", 900);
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
