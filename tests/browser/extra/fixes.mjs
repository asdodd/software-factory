// The Suggested Fixes page: its suggestions, Not Now across a reload, Show Again, and a ticket made from one.
import {drive, wait} from "../page.mjs";

await drive(() => ["factory.board_sim", "--limits", "requests", "--no-open", "--port", "0", "--pace", "4", "--tickets", "5"], async ({js, check, until, same, press, send, shot, problems}) => {
  const setUp = `window.page = document.querySelector("#fixes"); window.listed = (part) => [...page.querySelectorAll(part + " li[data-row]")];
    window.titles = (part) => listed(part).map((c) => c.querySelector("h3").firstChild.textContent); true`;
  const open = async () => { await js(setUp); await js("document.querySelector('[data-page=fixes]').click()"); await until("problems are suggested", "listed('.shown').length > 1"); };
  await open();
  await same("the first is selected, and has the keys", "listed('.shown')[0].getAttribute('aria-selected') + listed('.shown')[0].querySelectorAll('[data-hot]').length + page.querySelectorAll('[data-hot^=\"Shift\"]').length", "true24");
  await same("each says what to look at and has evidence", "listed('.shown').every((c) => c.textContent.includes('Look first:') && c.querySelectorAll('ul li').length)", true);
  const scheme = async (value) => { await send("Emulation.setEmulatedMedia", {features: [{name: "prefers-color-scheme", value}]}); await wait(200); };
  for (const colors of ["light", "dark"]) {
    await scheme(colors); await shot(`fixes-${colors}`);
    await send("Emulation.setDeviceMetricsOverride", {width: 390, height: 800, deviceScaleFactor: 1, mobile: true}); await wait(300);
    await same(`nothing is wider than a phone, ${colors}`, "document.documentElement.scrollWidth <= innerWidth", true); await shot(`fixes-phone-${colors}`);
    await send("Emulation.clearDeviceMetricsOverride"); await wait(200);
  }
  await js("document.activeElement.blur()"); await press("ArrowDown");
  await same("down selects the next", "listed('.shown')[1].getAttribute('aria-selected')", "true");
  await press("ArrowUp"); await js("window.first = titles('.shown')[0]; true");
  await press("N", 8);
  await until("Not Now hides the selected one", "!titles('.shown').includes(first) && page.querySelector('.hidden-ones').textContent === 'Show Hidden (1)'");
  await js("window.gone = first; true"); const gone = await js("gone");
  await send("Page.reload"); await wait(1500); await open();
  await same("it stays hidden after a reload", `titles('.shown').includes(${JSON.stringify(gone)})`, false);
  await press("h"); await until("H shows the hidden ones", `listed('.put-away').length === 1 && listed('.put-away')[0].offsetHeight && titles('.put-away')[0] === ${JSON.stringify(gone)}`);
  await same("the count is of what is shown", "page.querySelector('.count').textContent", "1 of 1");
  await shot("fixes-hidden");
  await press("S", 8); await until("Show Again brings it back", "page.querySelector('.put-away').dataset.count === '0'");
  await press("h"); await until("and H goes back", `titles('.shown').includes(${JSON.stringify(gone)}) && listed('.shown')[0].offsetHeight`);
  await js("window.wanted = titles('.shown')[0]; true"); const wanted = await js("wanted");
  await press("M", 8);
  await until("Make Ticket opens the form, filled in", `(() => { const box = document.querySelector("#new-ticket"), f = box.querySelector("form").elements;
    return box.open && f.title.value === ${JSON.stringify(wanted)} && f.what.value.includes("Evidence") && f.done.value.includes("Environment Health"); })()`);
  await shot("fixes-ticket");
  await js("document.querySelector('#new-ticket form').requestSubmit()");
  await until("the ticket somebody else made is shown instead", "document.querySelector('#similar[open]')?.textContent.includes('SIM-791')");
  await same("with its title, status, link and hot keys", `(() => { const row = document.querySelector('#similar li'), open = row.querySelector('.open');
    return [row.querySelector('span').textContent, row.querySelector('small').textContent, open.getAttribute('href').endsWith('/tickets/SIM-791'), open.dataset.hot, document.querySelector('#similar .anyway').dataset.hot].join('|'); })()`,
    "The nightly jobs machine is down on Test|To Do|true|1|Shift+M");
  for (const colors of ["light", "dark"]) {
    await scheme(colors); await shot(`similar-${colors}`);
    await send("Emulation.setDeviceMetricsOverride", {width: 390, height: 800, deviceScaleFactor: 1, mobile: true}); await wait(300);
    await same(`the choice fits a phone, ${colors}`, "document.querySelector('#similar').scrollWidth <= innerWidth", true); await shot(`similar-phone-${colors}`);
    await send("Emulation.clearDeviceMetricsOverride"); await wait(200);
  }
  await js("document.querySelector('#similar [data-close]').click()");
  await until("closing it makes nothing", "!document.querySelector('#similar').open && document.querySelector('#new-ticket [role=status]').textContent === 'Nothing was made.'");
  await js("document.querySelector('#new-ticket form').requestSubmit()");
  await until("asked again, it shows again", "Boolean(document.querySelector('#similar[open] .open'))");
  await js("document.querySelector('#similar .anyway').click()");
  await until("the ticket is made and listed", "!document.querySelector('#new-ticket').open && /Made SIM-/.test(document.querySelector('#ready [role=status]').textContent)");
  await js("document.querySelector('[data-page=fixes]').click()");
  await until("the suggestion names its ticket and can't make another", `listed('.shown').some((c) => c.textContent.includes('Ticket:') && !c.querySelector('button:not(.unread)') && c.querySelector('h3').firstChild.textContent === ${JSON.stringify(wanted)})`);
  await shot("fixes-ticketed");
  const alarm = "Ops: portal-5xx-errors alarm is on";
  await js(`listed('.shown').find((c) => c.querySelector('h3').firstChild.textContent === ${JSON.stringify(alarm)}).querySelector('[data-ticket]').click()`);
  await until("the form opens for the alarm", `document.querySelector('#new-ticket').open && document.querySelector('#new-ticket form').elements.title.value === ${JSON.stringify(alarm)}`);
  // The form takes no second send until the list of the first ticket has been read again.
  await until("its ticket is shown", "document.querySelector('#similar[open]')?.textContent.includes('SIM-792') || (document.querySelector('#new-ticket form').requestSubmit(), false)");
  await js("window.one = document.querySelector('#similar .open'); one.removeAttribute('target'); one.addEventListener('click', (e) => e.preventDefault()); one.click()");
  await until("picking it closes both", "!document.querySelector('#similar').open && !document.querySelector('#new-ticket').open");
  await js("document.querySelector('[data-page=fixes]').click()");
  await until("and the suggestion shows that ticket", `listed('.shown').some((c) => c.textContent.includes('Ticket: SIM-792') && c.querySelector('h3').firstChild.textContent === ${JSON.stringify(alarm)})`);
  await js("window.looked = listed('.shown').find((c) => c.querySelector('[data-look]')).dataset.id; page.querySelector(`[data-id='${looked}'] [data-look]`).click()");
  await until("an agent can look into one", "/as soon as one is free|is looking into it/.test(page.querySelector(`[data-id='${looked}'] .calls`).textContent)"); await shot("fixes-looked");
  await js("page.querySelector('[data-ops]').click()");
  await until("an agent can be set to look for causes", "document.querySelector('#task').open && document.querySelector('#task form').elements.name.value === 'Check Operations' && location.hash === '#recurring'");
  check("no script errors", !problems.some((p) => !/favicon|404/.test(p)), problems.join("\n"));
}, {longest: 120});
