// Import Repos on Settings: find a group's repos, pick, and save.
import {drive, wait} from "../page.mjs";

await drive(() => ["factory.board_sim", "--limits", "requests", "--no-open", "--port", "0", "--pace", "4", "--tickets", "4"], async ({js, check, until, same, press, type, send, shot, problems}) => {
  await js(`window.dlg = document.querySelector("#import-repos"); window.told = () => dlg.querySelector(".told").textContent;
    window.pickers = () => [...dlg.querySelectorAll("tbody select")]; window.picker = (name) => pickers().find((s) => s.ariaLabel.endsWith(" " + name));
    window.setting = (name) => document.querySelector('#settings [data-name="' + name + '"] textarea').value;
    document.querySelector('[data-page=settings]').click()`);
  await until("the settings are listed", "document.querySelectorAll('#settings [data-row]').length > 25");
  await press("r"); await same("R opens it, ready to type", "dlg.open && document.activeElement.name", "where");
  await type("nowhere"); await press("Enter");
  await until("a group that isn't there is said", "told().includes('There is no nowhere')");
  await js("document.activeElement.form.elements.where.select()"); await type("acme/apps"); await press("Enter");
  await until("its repos are listed", "told().startsWith('Found ')");
  await same("two with one name are told apart", "[...dlg.querySelectorAll('tbody td:first-child')].map((c) => c.firstChild.data).filter((n) => n.endsWith('api')).join()", "api,web-api");
  await same("what is known keeps its place", "picker('payroll-by-acme').value + picker('portal').value", "branchuse");
  await same("an archived one is left out", "picker('old-portal').value", "skip");
  await js("picker('maps-by-orbit').value = 'branch'; true"); await wait(200); await shot("import-repos");
  await same("nothing is wider than its box", "dlg.scrollWidth <= dlg.clientWidth", true);
  await send("Emulation.setDeviceMetricsOverride", {width: 390, height: 800, deviceScaleFactor: 1, mobile: true}); await wait(300);
  await same("nor on a phone", "dlg.scrollWidth <= dlg.clientWidth && document.documentElement.scrollWidth <= innerWidth", true); await shot("import-repos-phone");
  await send("Emulation.clearDeviceMetricsOverride");
  await js("dlg.querySelector('.pick').requestSubmit()");
  await until("Save adds them", "told().includes('3 of them new') && told().includes('Branch only: payroll-by-acme, maps-by-orbit')");
  await until("and the page shows it", "setting('code.branch_only') === 'payroll-by-acme, maps-by-orbit' && setting('scope.repos').includes('web-api')");
  check("no script errors", !problems.some((p) => !/favicon|404|400/.test(p)), problems.join("\n"));
});
