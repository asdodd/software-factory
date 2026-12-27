// Claim Until Full: asks first, then claims from the top of the list, and no more than there is room for.
import {drive, wait} from "../page.mjs";

await drive(() => ["factory.board_sim", "--limits", "requests", "--no-open", "--port", "0", "--pace", "4", "--tickets", "5", "--max-tickets", "4"], async ({js, check, until, same, press, shot, problems}) => {
  await js("window.keys = () => [...document.querySelectorAll('#ready [data-claim]')].filter((b) => b.getClientRects().length).map((b) => b.dataset.claim); window.fill = document.querySelector('.fill'); document.querySelector('[data-page=ready]').click()");
  await until("two are ready, with room for one", "keys().length === 2 && document.querySelector('#claimed').textContent.startsWith('3 of 4')");
  const [first, second] = JSON.parse(await js("JSON.stringify(keys())"));
  await press("g", 8); await same("the first press asks, with the number", "fill.textContent", "Click Again to Claim 1"); await shot("claim-until-full");
  await press("g", 8);
  await until("the top one is claimed", `document.querySelector('#ready [role=status]').textContent === 'Claimed 1: ${first}.'`);
  await same("the other is left", "keys().join()", second);
  await until("the factory is full", "document.querySelector('#claimed').dataset.full === 'yes'"); await wait(300);
  await press("g", 8); await until("and says so", "/There is no room/.test(document.querySelector('#ready [role=status]').textContent)");
  check("no script errors", !problems.some((p) => !/favicon|404/.test(p)), problems.join("\n"));
});
