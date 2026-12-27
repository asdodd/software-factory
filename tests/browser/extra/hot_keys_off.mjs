// Switching hot keys off and on again.
import {drive, wait} from "../page.mjs";

await drive(() => ["factory.board_sim", "--limits", "requests", "--no-open", "--port", "0", "--pace", "4", "--tickets", "5"], async ({js, check, until, same, press, send, shot, problems}) => {
  const setUp = `window.posts = []; const real = fetch; window.fetch = (...a) => { if (a[1]?.method === "POST") posts.push(String(a[1].body)); return real(...a); };
    window.boxes = () => [...document.querySelectorAll("[data-label], kbd")].filter((one) => one.getClientRects().length && !/^(Ctrl|←|→)/.test(one.dataset.label ?? "")
      && (one.tagName === "KBD" || getComputedStyle(one, "::after").display !== "none" && getComputedStyle(one, "::after").content !== "none")).map((one) => one.textContent + one.dataset.label);
    window.told = () => [...document.querySelectorAll("[data-hot][title]")].filter((one) => one.title.includes("(" + one.dataset.hot + ")")).length;
    window.note = () => document.querySelector(".keys-said:popover-open")?.textContent ?? "";
    window.off = () => document.querySelector("nav [data-keys]").textContent; true`;
  const big = async () => { await press("O", 8); await wait(80); };
  await js(setUp);
  await until("cards appear", "document.querySelectorAll('article').length > 0");
  await js("document.querySelector('[data-toggle]').click()"); await wait(300);
  await same("hot keys are on at first", "[off(), boxes().length > 0, told() > 0].join()", "Hot Keys,true,true");
  await big();
  await same("Shift+O switches them off and says so", "note()", "Hot keys are off. Press Shift+O to switch them on again.");
  await same("the tab shows Off, and no letter box or key in a tooltip is left", "[off(), boxes().join(' '), told()].join()", "Hot KeysOff,,0");
  await js("document.querySelector('article .body').click()");
  await wait(200);
  await same("a selected ticket shows no letter either", "[document.querySelectorAll('article.open').length, boxes().join(' '), told()].join()", "1,,0");
  await shot("keys-off");
  for (const key of ["m", "v", "2", "b", "/", "x"]) await press(key);
  for (const key of ["H", "X", "F"]) await press(key, 8);
  await wait(300);
  await same("no key does anything", "[document.activeElement.tagName, location.hash, document.body.classList.contains('wide'), document.querySelector('#context').open, posts.length, document.querySelector('#all button').textContent].join()", "BUTTON,,true,false,0,Halt All Tickets");
  await js("window.got = []; document.addEventListener('keydown', (e) => got.push(e.key)); document.querySelector('nav [data-keys]').focus()");
  const space = {key: " ", code: "Space", windowsVirtualKeyCode: 32};
  await send("Input.dispatchKeyEvent", {...space, type: "keyDown", text: " "}); await send("Input.dispatchKeyEvent", {...space, type: "keyUp"}); await wait(100);
  await same("Space is no hot key, and still presses the focused button", "[got.length, document.querySelector('#keys').open].join()", "0,true");
  await press("Escape"); await js("document.activeElement.blur()");
  await press("Escape"); await same("Escape still unselects", "document.querySelectorAll('article.open').length", 0);
  await press("ArrowDown"); await same("the arrows still select", "document.querySelectorAll('article.open').length", 1);
  await js("document.querySelector('nav [data-page=ready]').click()"); await until("Up Next fills", "document.querySelectorAll('#ready tbody tr').length > 0");
  await press("ArrowDown"); await press("v"); await press("s"); await press("C", 8); await press("L", 8); await press("N", 8); await wait(300);
  await same("nor on another page", "[document.querySelectorAll('dialog[open]').length, posts.filter((p) => !p.includes('line=ready')).length, boxes().join(' '), told()].join()", "0,0,,0");
  await shot("keys-off-ready");
  for (const page of await js("[...document.querySelectorAll('nav [data-page]')].map((b) => b.dataset.page)")) {
    await js(`location.hash = '${page}'; document.activeElement.blur()`); await wait(500);
    for (const key of ["n", "c", "e", "r", "t", "1"]) await press(key);
    await same(`${page} shows no letter and takes none`, "[location.hash, document.querySelectorAll('dialog[open]').length, boxes().join(' '), told()].join()", `#${page},0,,0`);
  }
  await js("document.querySelector('#filter').focus()"); await big();
  await same("Shift+O in a text box is only text", "off()", "Hot KeysOff");
  await js("document.activeElement.blur(); location.reload()"); await wait(1500); await js(setUp);
  await same("a reload keeps them off", "[off(), boxes().join(' '), told()].join()", "Hot KeysOff,,0");
  await big();
  await same("the same key switches them on again", "[off(), note(), boxes().length > 0, told() > 0].join('|')", "Hot Keys|Hot keys are on. Press Shift+O to switch them off.|true|true");
  await press("1"); await until("and a letter works again", "location.hash === '#board'");
  await until("the line goes away", "!note()", 80);
  await js("document.querySelector('nav [data-keys]').click()");
  await same("the pop-up's switch is on, and lists the key", "[document.querySelector('.keys-switch input').checked, document.querySelector('#keys').textContent.includes('Switch hot keys off')].join()", "true,true");
  await shot("keys-switch");
  await js("document.querySelector('.keys-switch input').click()");
  await same("the switch turns them off, with the line over the pop-up", "[off(), note() !== ''].join()", "Hot KeysOff,true");
  await shot("keys-switch-off");
  await press("x"); await same("X does not close the pop-up then", "document.querySelector('#keys').open", true);
  await big(); await same("the key works inside the pop-up", "[off(), document.querySelector('.keys-switch input').checked].join()", "Hot Keys,true");
  await big(); await press("Escape");
  await send("Emulation.setDeviceMetricsOverride", {width: 390, height: 844, deviceScaleFactor: 1, mobile: true});
  await js("document.querySelector('[data-toggle]').click()"); await wait(400);
  for (const theme of ["light", "dark"]) {
    await send("Emulation.setEmulatedMedia", {features: [{name: "prefers-color-scheme", value: theme}]});
    await big(); await big(); await shot(`keys-off-phone-${theme}`);
    await same("the line leaves the sidebar in sight", "document.querySelector('.keys-said').getBoundingClientRect().left >= document.querySelector('nav').getBoundingClientRect().right", true);
    await js("document.querySelector('.keys-said').hidePopover()"); await shot(`keys-off-tab-${theme}`);
    await js("document.querySelector('nav [data-keys]').click()"); await shot(`keys-switch-phone-${theme}`); await press("Escape");
  }
  check("no script errors", !problems.some((p) => !/favicon|404/.test(p)), problems.join("\n"));
});
