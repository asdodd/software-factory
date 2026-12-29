// Execute Plan: how far each ticket of a plan is, and starting one that was just made on Plan Work.
import {drive, wait} from "../page.mjs";

await drive(() => ["factory.board_sim", "--no-open", "--port", "0", "--pace", "2", "--tickets", "14", "--max-tickets", "20"], async ({send, js, until, same, press, shot}) => {
  await js(`localStorage.setItem("plan", "ids"); location.hash = "execute"; window.page = document.querySelector("#execute");
    window.boxes = () => [...page.querySelectorAll(".plan-box")];
    window.box = (name) => boxes().find((one) => one.textContent.includes(name));
    window.far = () => page.querySelector(".far p").textContent;
    window.pick = (value) => { const s = page.querySelector("[name=plan]"); s.value = value; s.dispatchEvent(new Event("input", {bubbles: true})); }; true`);
  await until("the tickets show how far they are", "boxes().length === 7 && box('SIM-901').dataset.kind === 'merged' && /^2 of 7 merged/.test(far())");
  await until("one the factory holds says what its card says", "box('SIM-2').textContent.includes('Needs your answer') && box('SIM-5').textContent.includes('Plan paused') && box('SIM-5').title.includes('Waits for SIM-2, SIM-8')");
  await js("box('SIM-2').click(); true"); await same("a click shows the ticket", "page.querySelector('aside h3').textContent === box('SIM-2').querySelector('b').textContent && !page.querySelector('[data-context]').hidden", true);
  await wait(200); await shot("execute");
  await press("f"); await until("Full Context opens", "[...document.querySelectorAll('dialog[open]')].length === 1");
  await js("document.querySelector('dialog[open]').close(); true");
  await press("ArrowRight"); await same("an arrow key goes to the next one", "page.querySelector('.plan-box.chosen') !== box('SIM-2')", true);
  for (let i = 0; i < 9 && !await js("Boolean(document.activeElement.closest('nav'))"); i++) await press("ArrowLeft");
  await same("left from the leftmost ticket goes to the sidebar", "document.activeElement.textContent", "Execute Plan");
  await press("ArrowRight");

  await js("pick('taxes')"); await until("another plan can be picked, with nothing made yet", "boxes().length === 4 && boxes().every((one) => one.textContent.includes('Not Made'))");
  await same("a plan without tickets can't start", "page.querySelector('[data-go]').disabled", true);
  await js(`window.ask = async (request) => (await fetch("", {method: "POST", body: new URLSearchParams({line: "plan " + JSON.stringify(request)})})).text(); true`);
  await js(`(async () => { const plan = JSON.parse(page.querySelector("[data-plans]").dataset.plans).find((one) => one.id === "taxes");
    for (const one of plan.boxes) { one.done = "It works"; one.text = "Do it"; }
    await ask({...plan, do: "save"}); return ask({do: "make", id: "taxes"}); })()`);
  await until("made tickets say what they wait for", "boxes().filter((one) => /Waits for SIM-\\d+/.test(one.textContent)).length === 3 && !page.querySelector('[data-go]').disabled", 100);
  await press("S", 8); await press("S", 8);
  await until("Start Plan has the first one claimed, and only that one", "page.querySelector('[data-go]').textContent === 'Pause Plan' && !/Ready|Next in line|Not Made/.test(box('Read the tax').textContent) && boxes().filter((one) => /Waits for/.test(one.textContent)).length === 3");
  await until("its card is on the dashboard", "[...document.querySelectorAll('main article')].some((one) => one.textContent.includes('Read the tax'))"); await shot("execute-going");
  await press("S", 8); await until("one press pauses it", "page.querySelector('[data-go]').textContent === 'Start Plan'");
  await send("Emulation.setDeviceMetricsOverride", {width: 390, height: 800, deviceScaleFactor: 1, mobile: true}); await wait(400);
  await same("nothing is wider than a phone", "document.documentElement.scrollWidth <= innerWidth", true); await shot("execute-phone");
});
