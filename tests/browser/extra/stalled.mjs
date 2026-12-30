// A card on which nothing has happened for too long stands out, and See What Needs You goes to it.
import {drive} from "../page.mjs";

await drive(() => ["factory.board_sim", "--limits", "requests", "--no-open", "--port", "0", "--pace", "9"], async ({send, js, check, until, same, press, shot, problems}) => {
  await until("the forgotten ticket is marked", "Boolean(document.querySelector('main article[data-stalled]'))");
  await js("window.box = document.querySelector('#context'); window.slow = [...document.querySelectorAll('main article[data-stalled]')].find((one) => one.innerText.includes('Sort invoices')); true");
  await same("it says why without being opened", "slow.querySelector('.stalled').getClientRects().length > 0 && slow.innerText.includes('May be stuck. Nothing has happened for')", true);
  await same("how long is beside it", "slow.querySelector('h3 span').textContent", "2h");
  await same("the advice isn't cut off", "slow.querySelector('.stalled').scrollHeight <= slow.querySelector('.stalled').clientHeight + 1", true);
  await same("its outline differs", "getComputedStyle(slow).borderTopStyle", "dashed");
  await same("others aren't marked", "document.querySelectorAll('main article:not([data-stalled]) .stalled').length", 0);
  await js("slow.scrollIntoView({block: 'center'}); true"); await shot("stalled");
  await send("Emulation.setDeviceMetricsOverride", {width: 390, height: 844, deviceScaleFactor: 1, mobile: true});
  await same("it fits a phone", "document.documentElement.scrollWidth <= 390", true);
  await js("slow.scrollIntoView({block: 'center'}); true"); await shot("stalled-phone");
  await send("Emulation.clearDeviceMetricsOverride");
  const count = await js("document.querySelectorAll('main article').length");
  await js("window.seen = []; true"); await press("n");
  for (let i = 0; i < count && !await js("seen.includes(slow.querySelector('h3 button').textContent)"); i++) {
    await until("a ticket is open", "box.open && !box.querySelector('.next').hidden");
    await js("seen.push([...document.querySelectorAll('main article h3 button')].map((one) => one.textContent).find((one) => one.startsWith(box.dataset.key))); true");
    if (!await js("seen.includes(slow.querySelector('h3 button').textContent)")) await press("n");
  }
  await same("See What Needs You reaches it", "slow.querySelector('h3 button').textContent.startsWith(box.dataset.key)", true);
  await until("and its panel shows", "box.querySelector('.page').textContent.includes('May be stuck')"); await shot("stalled-open");
  check("no script errors", !problems.some((p) => !/favicon|404/.test(p)), problems.join("\n"));
});
