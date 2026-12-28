// Getting Started's practice board: the board starts it on a port of its own, it is marked, and stops when asked.
import {drive, wait} from "../page.mjs";

await drive(() => ["factory.board_sim", "--limits", "requests", "--no-open", "--port", String(20000 + Math.floor(Math.random() * 20000)), "--pace", "4", "--tickets", "5"], async ({js, check, until, shot, problems}) => {
  await js("window.safe = document.querySelector('#start .safe'); window.one = (name) => safe.querySelector(`[data-practice=${name}]`); location.hash = 'start'; true");
  await until("the page offers one", "safe.getClientRects().length > 0 && !one('start').hidden && safe.querySelector('a').hidden");
  await js("one('start').click()");
  await until("it starts, and says where", "!safe.querySelector('a').hidden && /port \\d+/.test(safe.textContent) && one('start').hidden && !one('stop').hidden", 300); await shot("practice-running");
  const link = await js("safe.querySelector('a').href");
  check("on the board's port plus one", Number(new URL(link).port) === Number(await js("location.port")) + 1, link);
  const page = await (await fetch(link)).text();
  check("it is marked as practice", page.includes("<title>PRACTICE") && page.includes("class=\"practice-stripe\""));
  await js("one('stop').click()");
  await until("Stop Practice stops it", "safe.querySelector('a').hidden && !one('start').hidden", 300);
  let answers = true;
  for (let i = 0; i < 20 && answers; i++) { answers = await fetch(link).then(() => true, () => false); await wait(200); }
  check("and nothing answers there", !answers);
  check("no script errors", !problems.some((p) => !/favicon|404/.test(p)), problems.join("\n"));
}, {longest: 150});
