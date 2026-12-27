// The line about this computer's sleep: what it says, and that it stays closed.
import {drive, wait} from "../page.mjs";

const script = `window.slept = "[]"; const ask = window.fetch;
  window.fetch = (what, ...more) => what === "naps" ? Promise.resolve(new Response(window.slept)) : ask(what, ...more);
  const every = window.setInterval; window.setInterval = (run, ms) => every(run, ms === 30000 ? 200 : ms);`;

await drive(() => ["factory.board_sim", "--limits", "requests", "--no-open", "--port", "0", "--pace", "4", "--tickets", "5"], async ({js, check, until, same, press, shot, problems}) => {
  await js("window.line = document.querySelector('.nap'); true");
  await same("nothing is said while it never slept", "line.hidden", true);
  await js("{ const to = Date.now() / 1000 - 60; window.slept = JSON.stringify([[to - 19800, to]]); }");
  await until("after a sleep it says how long", "!line.hidden && line.textContent.includes('(5 h 30 min)')"); await shot("naps");
  await press("x"); await wait(600);
  await same("X closes it for good", "line.hidden", true);
  await js("{ const to = Date.now() / 1000; window.slept = JSON.stringify([[to - 600, to]]); }");
  await until("the next sleep is told", "!line.hidden && line.textContent.includes('(10 min)')");
  check("no script errors", !problems.some((p) => !/favicon|404/.test(p)), problems.join("\n"));
}, {script});
