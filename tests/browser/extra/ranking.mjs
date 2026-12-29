// Models: the ranking and the defaults on Settings, Import Models, the Model Usage page, and who worked which step.
import {drive, wait} from "../page.mjs";

await drive(() => ["factory.board_sim", "--limits", "requests", "--no-open", "--port", "0", "--pace", "2"], async ({js, check, until, same, send, shot, problems}) => {
  await js(`window.form = (name) => document.querySelector('#settings [data-name="' + name + '"] form'); window.rank = () => form('agent.choose.ranking');
    window.order = () => [...rank().querySelectorAll('ol li')].map((one) => one.querySelector('b, span').textContent.trim()).join(); window.seen = (name) => Boolean(form(name)?.getClientRects().length);
    document.querySelector('[data-page=settings]').click()`);
  await until("the settings are listed", "document.querySelectorAll('#settings [data-row]').length > 25");
  await js("[...document.querySelectorAll('#settings .head')].find((one) => /^Models/.test(one.textContent.trim())).click()");
  await same("what only the switches need is not there while they are off", "[seen('agent.choose.ranking'), seen('agent.choose.below_percent'), seen('agent.choose.lowest_model')].join()", "false,false,false");
  const flip = (name, to) => js(`{ const f = form('${name}').elements[0]; f.value = '${to}'; f.dispatchEvent(new Event('input', {bubbles: true})); }`);
  await flip("agent.choose.by_difficulty", true); await until("a switch shows what it needs before it is saved", "seen('agent.choose.ranking') && seen('agent.choose.lowest_model') && !seen('agent.choose.below_percent')");
  await flip("agent.choose.by_limits", true); await until("and so does the other", "seen('agent.choose.below_percent')");
  await flip("agent.choose.by_limits", false); await until("which hides it again when it is turned back", "!seen('agent.choose.below_percent') && seen('agent.choose.ranking')");
  await until("the ranking lists five models", "rank().querySelectorAll('ol li').length === 5");
  await js("rank().scrollIntoView({block: 'center'})"); await wait(300); await shot("ranking");
  const first = await js("rank().querySelector('ol li').textContent");
  await js("rank().querySelectorAll('ol li')[1].querySelector('button').click()");
  check("a model can move up", await js("rank().querySelector('ol li').textContent") !== first, first);
  await js("window.old = rank(); rank().requestSubmit()");
  await until("and the order is saved", "rank() !== old && /is now/.test(rank().querySelector('[role=status]').textContent)");
  check("in the new order", await js("rank().querySelector('ol li').textContent") !== first);
  await js("{ const f = form('agent.choose.by_limits'); window.old = f; f.elements[0].value = 'true'; f.requestSubmit(); }");
  await until("switching on Save Limits shows what it needs", "seen('agent.choose.below_percent') && seen('agent.choose.lowest_model')"); await shot("ranking-limits");
  await js("document.querySelector('#settings .imports button').click()");
  await until("Import Models says who could not be asked", "/nobody can be asked/.test(document.querySelector('#settings .imports').textContent)");
  await send("Emulation.setDeviceMetricsOverride", {width: 390, height: 800, deviceScaleFactor: 1, mobile: true}); await wait(300);
  await js("rank().scrollIntoView({block: 'center'})");
  await same("it fits a phone", "document.documentElement.scrollWidth <= innerWidth", true); await shot("ranking-phone");
  await send("Emulation.clearDeviceMetricsOverride");
  await js("document.querySelector('[data-page=models]').click()");
  await until("every model is listed, with what it is the default for", "document.querySelectorAll('#models tbody tr').length === 5 && /Triage, Plan, Build/.test(document.querySelector('#models').textContent)"); await shot("models-page");
  await js("document.querySelector('[data-page=done]').click()");
  await until("a finished ticket says which model did which step", "/Triage, Plan and Build: claude-opus-5-5 \\(high\\)/.test(document.querySelector('#done').textContent)"); await shot("models-done");
  await js("document.querySelector('[data-page=board]').click()");
  await same("so does each card with an MR, before any agent has run", "(() => { const cards = [...document.querySelectorAll('main article')].filter((one) => /MR \\d+ \\(/.test(one.textContent) && !/Hand to the Factory/.test(one.textContent)); return cards.length > 7 && cards.every((one) => /claude-|gpt-/.test(one.textContent)); })()", true);
  await js("[...document.querySelectorAll('main article')].find((one) => /Models/.test(one.textContent)).querySelector('h3 button').click()"); await wait(400); await shot("models-card");
  check("no script errors", !problems.some((p) => !/favicon|404|400/.test(p)), problems.join("\n"));
}, {longest: 120});
