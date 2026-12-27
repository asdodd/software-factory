// Below Up Next: a ready ticket that lacks something is named.
import {drive} from "../page.mjs";

await drive(() => ["factory.board_sim", "--limits", "requests", "--no-open", "--port", "0", "--pace", "4", "--tickets", "5"], async ({js, check, until, same, shot, problems}) => {
  await js("document.querySelector('[data-page=ready]').click()");
  await until("the ticket nobody has is named", "/SIM-790.*It is assigned to nobody/.test(document.querySelector('.left-out').textContent)");
  await same("and isn't in the list", "[...document.querySelectorAll('#ready tbody tr')].some((r) => r.textContent.includes('SIM-790'))", false);
  await shot("left-out");
  check("no script errors", !problems.some((p) => !/favicon|404/.test(p)), problems.join("\n"));
});
