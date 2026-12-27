// Plan Work: drawing with the mouse and with the keys, what an agent suggests, and making the tickets.
import {drive, wait} from "../page.mjs";

await drive(() => ["factory.board_sim", "--no-open", "--port", "0", "--pace", "0.3", "--tickets", "3"], async ({send, js, until, same, type, press, shot}) => {
  await js(`localStorage.setItem("plan", "taxes"); location.hash = "planning"; window.page = document.querySelector("#planning");
    window.titles = () => [...page.querySelectorAll(".plan-box b")].map((one) => one.textContent);
    window.box = (name) => [...page.querySelectorAll(".plan-box")].find((one) => one.textContent.includes(name));
    window.arrows = () => page.querySelectorAll("path.hit").length;
    window.said = () => page.querySelector("[role=status]").textContent;
    window.field = (name) => page.querySelector("form").elements[name];
    window.at = (node) => { const r = node.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; }; true`);
  const mouse = async (type, [x, y]) => send("Input.dispatchMouseEvent", {type, x, y, button: "left", buttons: 1, clickCount: 1});
  const drag = async (from, to) => {
    const a = await js(`at(${from})`), b = await js(`at(${to})`);
    await mouse("mousePressed", a); await mouse("mouseMoved", [(a[0] + b[0]) / 2, a[1]]); await mouse("mouseMoved", b); await mouse("mouseReleased", b);
  };
  await until("the plan of the simulator is drawn", "titles().length === 4 && arrows() === 3");

  await js("box('Read the tax').focus(); true"); await drag("box('Read the tax')", "box('Read the tax')");
  await same("a plan saved earlier opens with its text, under the names a ticket has", "['text', 'done'].map((name) => field(name).labels[0].firstChild.textContent.trim()).join() + '|' + field('text').value", "Description,Acceptance Criteria|Ask it for each country's rate.");
  await press("Escape"); await press("Escape");
  await press("a"); await type("Tell customers");
  await until("a new ticket is saved by itself", "titles().includes('Tell customers') && said() === 'Saved'");
  await press("Escape"); await same("Escape leaves the text box, and the ticket stays selected", "document.activeElement.matches('input') + box('Tell customers').className", "falseplan-box chosen");
  await drag("box('Remove the old').querySelector('i')", "box('Tell customers')");
  await same("dragging the dot to a ticket makes an arrow", "arrows()", 4);
  await drag("box('Tell customers').querySelector('i')", "box('Read the tax')");
  await same("an arrow that closes a loop is refused", "[arrows(), said()].join()", "4,That arrow would make these tickets wait for each other.");
  const before = await js("box('Tell customers').style.top");
  await drag("box('Tell customers')", "page.querySelector('.plan-canvas')");
  await same("a ticket can be dragged, and stays selected", `[box('Tell customers').style.top !== "${before}", box('Tell customers').classList.contains('chosen')].join()`, "true,true");
  await press("t"); await until("Tidy Up puts what waits further right", "parseInt(box('Tell customers').style.left) > parseInt(box('Remove the old').style.left)");
  await until("which is saved", "said() === 'Saved'"); await wait(300); await shot("planning");

  await press("ArrowLeft"); await same("an arrow key goes to the next ticket that way", "page.querySelector('.chosen b').textContent", "Remove the old rate table");
  await press("Delete"); await same("Delete removes it, with its arrows", "[titles().length, arrows()].join()", "4,2");
  await press("z"); await same("Undo brings all of it back", "[titles().length, arrows()].join()", "5,4");
  await js("box('Show the tax').focus(); true"); await press("Escape");
  await js("page.querySelector('.plan-canvas').scrollTo(0, 0)");
  await drag("box('Show the tax')", "box('Show the tax')"); await press("c");
  await same("Connect waits for the second ticket", "page.querySelector('[data-do=link]').textContent", "Pick the Waiting Ticket");
  await press("ArrowRight"); await press("Enter"); await same("and Enter connects it", "arrows()", 5);

  await press("M", 8); await press("M", 8);
  await until("tickets that aren't finished are not made", "/still needs/.test(said())");
  await press("Escape"); await js("box('Read the tax').focus(); true"); await drag("box('Read the tax')", "box('Read the tax')");
  await same("one ticket can be planned", "page.querySelector('[data-do=one]').textContent", "Plan This Ticket");
  await press(" "); await press("ArrowRight"); await press(" ");
  await same("Space marks tickets to plan together", "[page.querySelectorAll('.marked').length, page.querySelector('[data-do=one]').textContent].join()", "2,Plan These Tickets");
  await press("Escape"); await same("Escape unmarks them", "page.querySelectorAll('.marked').length", 0);
  await drag("box('Read the tax')", "box('Read the tax')");
  for (const type_ of ["mousePressed", "mouseReleased"]) await send("Input.dispatchMouseEvent", {type: type_, x: (await js("at(box('Show the tax'))"))[0], y: (await js("at(box('Show the tax'))"))[1], button: "left", buttons: 1, clickCount: 1, modifiers: 8});
  await same("Shift and a click does too", "page.querySelectorAll('.marked').length", 2);
  await press("Escape"); await drag("box('Read the tax')", "box('Read the tax')");
  await press("w"); await type("Smaller"); await press("Enter");
  await until("one run at a time", "page.querySelector('[data-do=all]').disabled && /Stop/.test(page.querySelector('.news').textContent)");
  await until("the suggestion for one ticket arrives", "field('text').value !== '' && /suggests changes/.test(page.querySelector('.news').textContent)");
  await js("box('Read the tax').focus(); true"); await wait(200); await shot("planning-one");
  await same("with what was asked, and the others as they were", "[/Asked for: Smaller/.test(page.querySelector('.suggested').textContent), /suggests changes: 2 tickets/.test(page.querySelector('.news').textContent)].join()", "true,true");
  await press("Escape"); await press("k"); await until("Clear drops them", "page.querySelector('.news').hidden");
  await press("P", 8); await until("Plan All Tickets starts", "/Stop/.test(page.querySelector('.news').textContent)");
  await press("S", 8); await until("and can be stopped", "page.querySelector('.news').hidden && !page.querySelector('[data-do=all]').disabled");
  await press("P", 8);
  await until("it says that an agent looks", "/will read the code|is reading the code/.test(page.querySelector('.news').textContent)");
  await until("the suggestions arrive, with a missing ticket", "/suggests changes: 6 tickets/.test(page.querySelector('.news').textContent) && box('Add a flag').classList.contains('hint')");
  await drag("box('Read the tax')", "box('Read the tax')"); await wait(200); await shot("planning-suggested");
  await press("y"); await until("Use This takes one", "field('done').value.startsWith('A test covers it') && /5 tickets/.test(page.querySelector('.news').textContent)");
  await press("Y", 8); await until("Use All takes the rest, and the new one is a ticket of the plan", "/No suggestions are left/.test(page.querySelector('.news').textContent) && !box('Add a flag').classList.contains('hint') && arrows() === 6");
  await until("which is saved too", "said() === 'Saved'");

  await press("M", 8); await press("M", 8);
  await until("Make Tickets makes them all", "[...page.querySelectorAll('.plan-box')].every((one) => /SIM-\\d+/.test(one.textContent))");
  await same("a made ticket can't be edited", "field('title').getClientRects().length", 0); await shot("planning-made");
  await js("location.hash = 'ready'"); await until("they are in Up Next, and say what they wait for", "/Tell customers/.test(document.querySelector('#ready').textContent) && /Waits for SIM-\\d+/i.test(document.querySelector('#ready').textContent)");
  await js("location.hash = 'planning'"); await js("page.querySelector('[data-do=new]').click(); true");
  await until("a new plan starts empty, with its name to type", "titles().length === 0 && document.activeElement === field('name')");
  await type("Next quarter"); await until("its name is kept", "said() === 'Saved' && page.querySelector('[name=plan]').selectedOptions[0].textContent === 'Next quarter'");
  await press("Escape"); await press("D", 8); await press("D", 8);
  await until("it can be deleted", "page.querySelector('[name=plan]').options.length === 1 && titles().length === 6");
  await send("Emulation.setDeviceMetricsOverride", {width: 390, height: 800, deviceScaleFactor: 1, mobile: true}); await wait(400);
  await same("nothing is wider than a phone", "document.documentElement.scrollWidth <= innerWidth", true); await shot("planning-phone");
});
