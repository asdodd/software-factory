// Completed Tickets without a mouse: its rows, drop-downs and sorting.
import {drive, wait} from "./page.mjs";

await drive(() => ["factory.board_sim", "--limits", "requests", "--no-open", "--port", "0", "--pace", "4", "--tickets", "5"], async ({js, check, until, same, type, press, send, shot, problems}) => {
  await js(`window.box = () => document.getElementById("done"); window.rows = () => [...box().querySelectorAll("tbody tr")];
    window.shown = () => rows().filter((r) => !r.hidden).map((r) => r.children[1].textContent).join();
    window.sel = () => rows().filter((r) => r.ariaSelected === "true").map((r) => r.children[1].textContent).join();
    window.followed = []; document.addEventListener("click", (e) => { const a = e.target.closest("a"); if (a) { followed.push(a.textContent + " " + a.target); e.preventDefault(); } });
    window.menu = () => document.activeElement.getAttribute("aria-label");
    window.order = () => { const h = box().querySelector("th[aria-sort$=ing]"); return h.textContent + " " + h.ariaSort; }; true`);
  const hit = async (key, modifiers = 0) => { await press(key, modifiers); await wait(60); };
  const choose = (label, value) => js(`(() => { const s = box().querySelector('[aria-label=${label}]'); s.value = "${value}"; s.dispatchEvent(new Event("input", {bubbles: true})); return true; })()`);
  await js("document.querySelector('[data-group=Tickets] > [data-fold]').click()"); await wait(300);
  const at = await js("(() => { const r = document.querySelector('[data-page=done]').getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; })()");
  for (const type of ["mousePressed", "mouseReleased"]) await send("Input.dispatchMouseEvent", {type, x: at[0], y: at[1], button: "left", clickCount: 1});
  await until("the finished tickets are listed", "rows().length === 7");
  await hit("Enter"); await same("after a click on the sidebar, Enter goes into the page", "document.activeElement.tagName", "BODY");
  await hit("ArrowDown"); await same("down selects the first row", "sel()", "SIM-901");
  await hit("ArrowDown"); await same("down again", "sel()", "SIM-902");
  await hit("ArrowUp"); await hit("ArrowUp"); await same("up stops at the top", "sel()", "SIM-901");
  await hit("Enter"); await same("Enter opens its ticket in a new tab", "followed.join()", "SIM-901 _blank");
  await js("followed.length = 0; rows()[0].children[1].textContent = 'SIM-901'; true"); await hit("Enter");
  await same("Enter on a ticket with no link does not open its MR", "followed.join()", "");
  for (let i = 0; i < 9; i++) await press("ArrowDown");
  await same("down stops at the bottom", "sel()", "SIM-907");
  await choose("When", "7"); await hit("ArrowUp"); await same("from a hidden row, an arrow goes back to a shown one", "sel()", "SIM-904");
  for (let i = 0; i < 9; i++) await press("ArrowUp");
  for (let i = 0; i < 9; i++) await press("ArrowDown");
  await same("rows the filters hide are skipped", "sel()", "SIM-904");
  await choose("When", ""); await wait(4500);
  await same("it stays selected when the list refreshes", "sel()", "SIM-904");
  await hit("1"); await js("document.querySelector('[data-page=done]').click()");
  await until("and after leaving the page and coming back", "sel() === 'SIM-904'");
  for (const [key, label] of [["w", "When"], ["r", "Repo"], ["e", "Result"], ["o", "Order"]]) {
    await hit(key); await same(`${key} goes to ${label}`, "menu()", label);
    await hit("s"); await hit("ArrowLeft"); await same(`keys do nothing in ${label}`, "order()", "Finished descending");
    await hit("Escape"); await same(`Escape leaves ${label}`, "document.activeElement.tagName", "BODY");
  }
  await hit("s"); await same("S sorts by the next column", "order()", "Ticket ascending");
  await hit("d"); await same("D turns the order around", "order()", "Ticket descending");
  await hit("s", 8); await hit("d", 8); await same("Shift and a letter does not sort", "order()", "Ticket descending");
  for (let i = 0; i < 6; i++) await press("s");
  await same("S comes round to the first column", "order()", "Finished descending");
  await same("every drop-down shows its key in a box at its right, inside it", `[...box().querySelectorAll("select")].map((s) => { const k = s.nextElementSibling.getBoundingClientRect(), i = s.getBoundingClientRect(); return s.dataset.hot === s.nextElementSibling.textContent && k.right <= i.right - 4 && k.left >= i.right - 52 && k.top >= i.top && k.bottom <= i.bottom ? s.dataset.hot : "bad"; }).join()`, "W,R,E,O");
  await hit("/"); await type("SIM-903"); await hit("s"); await same("keys are text in the filter", "order()", "Finished descending");
  await js("document.querySelector('#filter').value = 'SIM-903'; document.querySelector('#filter').dispatchEvent(new Event('input'))");
  await hit("Enter"); await same("Enter in the filter goes to the first match", "sel() + document.activeElement.tagName", "SIM-903BODY");
  await shot("tables");
  check("no script errors", !problems.some((p) => !/favicon|404/.test(p)), problems.join("\n"));
});
