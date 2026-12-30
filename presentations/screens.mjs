// Takes the pictures of the slides from the practice board: SHOTS=<folder> node presentations/screens.mjs
import {drive, wait} from "../tests/browser/page.mjs";

const SIZE = {width: 1400, height: 788, deviceScaleFactor: 1.5, mobile: false};

await drive(() => ["factory.board_sim", "--no-open", "--port", "0", "--pace", "2", "--tickets", "14", "--max-tickets", "20", "--limits", "requests"], async ({send, js, until, shot, type, press}) => {
  await send("Emulation.setEmulatedMedia", {features: [{name: "prefers-color-scheme", value: "dark"}]});
  await send("Emulation.setDeviceMetricsOverride", SIZE);
  await js(`localStorage.setItem("plan", "ids"); localStorage.setItem("started", "1");
    window.calm = () => { document.querySelectorAll("dialog[open]").forEach((one) => one.close());
      document.querySelectorAll("button").forEach((one) => { if (/^Got It/.test(one.textContent)) one.click(); }); };
    document.querySelector("#warning").showModal = () => {}; true`);
  const page = async (name, hash, ready, then = "true") => {
    await js(`calm(); location.hash = "${hash}"; true`);
    await until(`${name} is there`, ready);
    await js(`${then}; true`);
    await wait(900);
    await shot(name);
  };
  await until("the cards are there", "document.querySelectorAll('main article').length > 8", 300);
  await wait(6000);
  await page("board", "board", "/Working \\([1-9]/.test(document.querySelector('main').textContent)", "scrollTo(0, 0)");
  await js("calm(); openContext('SIM-2'); true");
  await until("the plan is there", "document.querySelector('#context .page .context') !== null");
  await wait(900);
  await shot("plan");
  await js("calm(); openContext('SIM-3'); true");
  const tool = (name) => `[...document.querySelectorAll('dialog[open] .terminal-tools button')].find((one) => one.textContent === '${name}' && one.getClientRects().length)`;
  await until("a terminal can be opened", `Boolean(${tool("Open Terminal")})`);
  await js(`${tool("Open Terminal")}.click(); true`);
  await until("it shows the agent", "document.querySelector('dialog[open] .xterm-rows')?.textContent.includes('Stand-in agent')");
  await type("Also round the total on the PDF");
  await press("Enter");
  await wait(900);
  await shot("terminal");
  await js("document.querySelector('dialog[open]').close(); true");
  await until("leaving offers to hand it back", "document.querySelector('#hand-back').open");
  await js("document.querySelector('#hand-back [value=yes]').click(); localStorage.setItem('plan', 'taxes'); true");
  await page("planning", "planning", "document.querySelectorAll('#planning .plan-box').length > 3");
  await js("localStorage.setItem('plan', 'ids'); true");
  await page("execute", "execute", "document.querySelectorAll('#execute .plan-box').length > 3", "document.querySelectorAll('#execute .plan-box')[2].click()");
  await page("environments", "environments", "document.querySelectorAll('#environments section').length > 0");
  await page("fixes", "fixes", "document.querySelector('#fixes button') !== null");
  await page("recurring", "recurring", "document.querySelector('.skill') !== null");
  await page("ranking", "settings", "document.querySelector('#settings [data-group=Models]') !== null", "const g = document.querySelector('#settings [data-group=Models]'), h = g.querySelector('.head'); if (h.getAttribute('aria-expanded') === 'false') h.click(); [...g.querySelectorAll('*')].find((one) => !one.children.length && one.textContent.trim().startsWith('Imported Models')).scrollIntoView({block: 'start'}); scrollBy(0, -document.querySelector('header').offsetHeight - 10)");
  await page("todos", "todos", "document.querySelector('#todos button') !== null");
  await js("calm(); location.hash = 'start'; true");
  await until("a repo can be learned", "document.querySelector('#start [data-learn=search]') !== null");
  await js("document.querySelector('#start [data-learn=search]').scrollIntoView({block: 'center'}); document.querySelector('#start [data-learn=search]').click(); true");
  await until("its pop-up is there", "document.querySelector('#learn-pick').open && !document.querySelector('#learn-pick .calls button').disabled");
  await wait(500);
  await shot("learn");
}, {longest: 180});
