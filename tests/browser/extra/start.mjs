// Getting Started: the practice board opens on the tour, and the guide makes a repo's setup ticket.
import {drive, wait} from "../page.mjs";

await drive(() => ["factory.local", "try", "--limits", "requests", "--no-open", "--port", "0", "--pace", "4", "--tickets", "5", "--max-tickets", "9"], async ({js, check, until, same, press, send, shot, problems}) => {
  await js("window.box = document.querySelector('#start'); window.tour = document.querySelector('.tour'); window.step = () => tour.querySelector('h2').textContent; true");
  await until("the tour starts by itself", "!tour.hidden && step() === 'The Dashboard' && document.querySelectorAll('article').length > 0"); await shot("tour");
  const seen = [];
  for (let i = 0; i < 7; i++) {
    await press("j"); await wait(700);
    seen.push(await js("(() => { const one = document.querySelector('.toured'); return Boolean(one && one.getClientRects().length && !tour.hidden); })()"));
    if (i === 2) { await same("Up Next is open for its step", "location.hash + document.querySelector('#ready').hidden", "#readyfalse"); await shot("tour-ready"); }
  }
  check("each step outlines what it is about", seen.length === 7 && seen.every(Boolean), seen.join());
  await same("the last step has no Next", "tour.querySelector('div').textContent.includes('8 of 8') && [...tour.querySelectorAll('button')].filter((b) => !b.hidden).length", 2);
  await press("k"); await same("K goes back", "step()", "Halt All Tickets");
  await js("[...tour.querySelectorAll('button')].find((b) => b.textContent === 'End Tour').click()");
  await same("it can be ended", "tour.hidden + String(document.querySelector('.toured'))", "truenull");
  await js("document.querySelector('nav [title^=\"Getting Started\"]').click()"); await until("its button opens the page, with the repos", "location.hash === '#start' && !box.hidden && box.querySelectorAll('.repos > li').length > 2"); await shot("start");
  await js("window.count = box.querySelectorAll('[data-setup]').length; box.querySelector('[data-setup]').click()");
  await until("a setup ticket is made, and not offered again", "/^Made SIM-/.test(box.querySelector('.mine [role=status]').textContent) && box.querySelectorAll('[data-setup]').length === count - 1 && box.querySelector('.all').textContent.includes('Being Set Up')", 15000); await shot("start-made");
  await js("box.querySelector('.repos').scrollIntoView()"); await shot("start-repos");
  await send("Page.reload"); await wait(1500);
  await until("a reload stays on the page", "location.hash === '#start' && !document.querySelector('#start').hidden && document.querySelectorAll('#start .repos > li').length > 2 && !document.querySelector('.tour')?.getClientRects().length");
  await js("window.box = document.querySelector('#start'); window.tour = document.querySelector('.tour'); true");
  await press("t"); await until("T starts the tour again", "box.hidden && !tour.hidden");
  check("no script errors", !problems.some((p) => !/favicon|404/.test(p)), problems.join("\n"));
});
