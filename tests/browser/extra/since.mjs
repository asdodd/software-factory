// Since You Left: nothing for a person who was just here, one line for one who comes back.
import {drive, wait} from "../page.mjs";

await drive(() => ["factory.board_sim", "--limits", "requests", "--no-open", "--port", "0", "--pace", "4", "--tickets", "5"], async ({js, check, until, same, press, shot, problems}) => {
  await until("the cards are there", "document.querySelector('article')");
  await same("a first visit says nothing", "document.querySelector('.since').hidden", true);
  await js("localStorage.setItem('here', Date.now() / 1000 - 9 * 3600); document.dispatchEvent(new PointerEvent('pointerdown'))");
  await until("coming back says what happened", "/^Since you left, 9 hours ago: 1 ticket merged/.test(document.querySelector('.since p').textContent)");
  await shot("since");
  await press("x"); await same("X closes it", "document.querySelector('.since').hidden", true);
  await js("document.dispatchEvent(new PointerEvent('pointerdown'))"); await wait(300);
  await same("and it stays closed", "document.querySelector('.since').hidden", true);
  check("no script errors", !problems.some((p) => !/favicon|404/.test(p)), problems.join("\n"));
});
