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
  await same("the legend lists the columns, each with its emblem", `[...page.querySelectorAll(".states h4")].every((head) =>
    getComputedStyle(head.querySelector(".emblem"), "::before").content.length > 2)
    && ["Needs You", "Working", "Waiting on CI", "Not Running"].every((name) => page.querySelector(".states").textContent.includes(name))`, true);
  await same("each box names its column beside its emblem", `boxes().filter((one) => {
    const emblem = one.querySelector(".emblem"), column = emblem.getAttribute("aria-label");
    return emblem.hidden || column !== emblem.dataset.column || getComputedStyle(emblem, "::before").content.length <= 2;
  }).length`, 0);
  await js(`window.color = (node) => getComputedStyle(node).getPropertyValue("--kind").trim();
    window.cut = () => boxes().flatMap((one) => [...one.querySelectorAll("b, em")])
      .filter((text) => text.scrollWidth > text.clientWidth + 1 || text.scrollHeight > text.clientHeight + 1)
      .map((text) => text.textContent).join(); true`);
  await same("the bar has the colors of the tickets, in their order",
    `[...page.querySelectorAll(".far i")].map(color).join() === boxes().map(color).join()`, true);
  await same("no key or state is cut off", "cut()", "");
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
  await js("pick('help')"); await until("a plan whose tickets all ended says so, with no button to pause it",
    "/^Finished [A-Z][a-z]+ \\d+, \\d{4} /.test(far()) && page.querySelector('aside .state').textContent.startsWith('Finished ') && page.querySelector('[data-go]').hidden");
  await js(`(async () => { const id = await ask({do: "new", name: "Skips"});
    const at = (name, x, y) => ({id: name, title: name, text: "", done: "", repo: "", x, y});
    await ask({do: "save", id, seen: 1, boxes: [at("one", 40, 40), at("two", 350, 40), at("three", 660, 40), at("back", 40, 220)],
      links: [["one", "three"], ["three", "back"]]});
    window.skips = id; })()`);
  await until("the new plan is listed", "[...page.querySelector('[name=plan]').options].some((one) => one.value === window.skips)");
  await js("pick(window.skips)"); await until("its boxes are drawn", "boxes().length === 4 && page.querySelectorAll('path[data-ends]').length === 2");
  await same("no arrow runs under a box it doesn't belong to", `[...page.querySelectorAll("path[data-ends]")].filter((path) => {
    const ends = path.dataset.ends.split(" ");
    for (let at = 0; at <= path.getTotalLength(); at += 3) {
      const point = path.getPointAtLength(at);
      if (boxes().some((one) => !ends.includes(one.dataset.box) && point.x > one.offsetLeft && point.x < one.offsetLeft + one.offsetWidth
        && point.y > one.offsetTop && point.y < one.offsetTop + one.offsetHeight)) return true;
    }
    return false;
  }).map((path) => path.dataset.ends).join()`, "");
  await shot("execute-around");
  await js("pick('taxes')");
  await send("Emulation.setDeviceMetricsOverride", {width: 390, height: 800, deviceScaleFactor: 1, mobile: true}); await wait(400);
  await same("no key or state is cut off on a phone either", "cut()", "");
  await same("nothing is wider than a phone", "document.documentElement.scrollWidth <= innerWidth", true); await shot("execute-phone");
});
