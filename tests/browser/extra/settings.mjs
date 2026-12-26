// The Settings page: its groups, the filter, and changing one.
import {drive, wait} from "../page.mjs";

await drive(() => ["factory.board_sim", "--limits", "requests", "--no-open", "--port", "0", "--pace", "4", "--max-tickets", "29"], async ({js, check, until, same, press, type, send, shot, problems}) => {
  await js(`window.shown = () => [...document.querySelectorAll('#settings [data-row]')].filter((r) => r.offsetHeight);
    window.form = (name) => document.querySelector('#settings [data-name="' + name + '"] form'); window.told = (name) => form(name).querySelector('[role=status]').textContent;
    document.querySelector('[data-page=settings]').click()`);
  await until("the settings are listed", "shown().length > 25");
  await same("the most claimed tickets", "form('supervisor.max_tickets').elements[0].value", "29");
  await press("e"); await same("E goes to the first", "document.activeElement.name", "supervisor.max_tickets");
  await js("document.activeElement.select()"); await type("30");
  await same("Save shows once it differs", "form('supervisor.max_tickets').querySelector('.set button').hidden", false);
  const reloaded = (name) => `form('${name}') !== window.old && told('${name}')`;
  await js("window.old = form('supervisor.max_tickets'); true");
  await press("Enter");
  await until("Enter saves", `${reloaded("supervisor.max_tickets")} === 'Claimed Tickets was 29 and is now 30.'`);
  await same("and it can go back", "form('supervisor.max_tickets').querySelector('.back').textContent", "Back to 5"); await wait(200); await shot("settings");
  await js(`(() => { const other = form('agent.max_reviews').elements[0], one = form('supervisor.max_failures').elements[0];
    window.old = one.form; other.value = "4"; other.dispatchEvent(new Event("input", {bubbles: true})); one.value = "6"; one.form.requestSubmit(); return true; })()`);
  await until("another one is saved", `${reloaded("supervisor.max_failures")}.endsWith('is now 6.')`);
  await same("what is typed but not saved stays, with its Save", "form('agent.max_reviews').elements[0].value + form('agent.max_reviews').querySelector('.set button').hidden", "4false");
  await js("form('supervisor.max_agents').elements[0].value = '0'; form('supervisor.max_agents').noValidate = true; form('supervisor.max_agents').requestSubmit()");
  await until("what makes no sense is refused", "told('supervisor.max_agents').includes('at least 1')");
  await js("form('supervisor.max_tickets').querySelector('.back').click()");
  await until("going back takes it out", "told('supervisor.max_tickets').endsWith('is now 5.') && form('supervisor.max_tickets').elements[0].value === '5'");
  await js("document.activeElement.blur(); document.querySelector('[data-page=ready]').click()");
  await until("the board goes by it without a restart", "document.querySelector('#ready .held').dataset.full === 'yes' && document.querySelector('#ready .held').textContent.includes(' of 5 claimed')");
  await js("document.querySelector('[data-page=settings]').click()");
  await js("document.querySelector('#filter').value = 'conflicts'; document.querySelector('#filter').dispatchEvent(new Event('input'))");
  await same("the filter leaves one, and its group", "shown().length + ' ' + [...document.querySelectorAll('#settings h3')].filter((h) => h.offsetHeight).length", "1 1");
  await js("document.querySelector('#filter').value = ''; document.querySelector('#filter').dispatchEvent(new Event('input'))");
  await send("Emulation.setDeviceMetricsOverride", {width: 390, height: 800, deviceScaleFactor: 1, mobile: true}); await wait(300);
  await same("nothing is wider than a phone", "document.documentElement.scrollWidth <= innerWidth", true); await shot("settings-phone");
  check("no script errors", !problems.some((p) => !/favicon|404|400/.test(p)), problems.join("\n"));
});
