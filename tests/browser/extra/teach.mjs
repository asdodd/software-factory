// How Does This Work?: a lesson with its diagrams, a question asked, the past ones, and deleting one.
import {drive} from "../page.mjs";

await drive(() => ["factory.board_sim", "--limits", "requests", "--no-open", "--port", "0", "--pace", "4", "--tickets", "5"], async ({js, check, until, same, press, shot, send, problems}) => {
  await js(`window.box = () => document.querySelector("#teach .lesson"); window.past = () => document.querySelector("#teach [data-past]");
    window.titles = () => [...(past()?.options ?? [])].map((one) => one.text); window.said = () => box().querySelector("h3")?.textContent; true`);
  await js("document.querySelector('[data-page=teach]').click()");
  await until("the past question is listed by its title", "titles().join() === 'How sign-in works · portal' && said() === 'How sign-in works'");
  await until("with a diagram of its parts and one of its flow", "box().querySelectorAll('figure .drawing svg').length >= 1", 300);
  await js("box().querySelectorAll('figure')[1].scrollIntoView()");
  await until("each drawn as it comes into view", "box().querySelectorAll('figure .drawing svg').length === 2", 300);
  await js("scrollTo(0, 0); document.querySelector('main').parentElement.scrollTop = 0");
  await send("Emulation.setEmulatedMedia", {features: [{name: "prefers-color-scheme", value: "dark"}]});
  await until("and again for the dark theme", "box().querySelectorAll('figure .drawing svg').length === 2", 300);
  await shot("teach");
  await press("a"); await same("A goes to the question", "document.activeElement.getAttribute('aria-label')", "Your Question");
  await send("Input.insertText", {text: "How are invoices numbered?"}); await press("Enter");
  await until("the question is listed as not answered, and shown", "titles()[0].includes('(not answered yet)') && box().querySelector('blockquote').textContent === 'How are invoices numbered?'");
  await until("the answer comes by itself, under the title it was given", "said()?.startsWith('A made-up lesson on') && titles()[0].startsWith('A made-up lesson on')", 200);
  await js("past().selectedIndex = 1; past().dispatchEvent(new Event('change', {bubbles: true}))");
  await until("an older one can be picked", "said() === 'How sign-in works'");
  await send("Page.reload"); await new Promise((done) => setTimeout(done, 1500));
  await js(`window.box = () => document.querySelector("#teach .lesson"); window.past = () => document.querySelector("#teach [data-past]");
    window.said = () => box().querySelector("h3")?.textContent; window.forget = () => document.querySelector("#teach [data-forget]"); true`);
  await until("it is still picked after a reload", "said() === 'How sign-in works'");
  await js("forget().click()"); await same("Delete asks first", "past().options.length + forget().textContent", "2Click Again to Delete");
  await js("forget().click()"); await until("and then deletes only that one", "past().options.length === 1 && said()?.startsWith('A made-up lesson on')");
  await js("forget().click()"); await js("forget().click()");
  await until("with none left the page says so", "!past() && !box().children.length && /Nothing asked yet/.test(document.querySelector('#teach').innerText)");
  check("no script errors", !problems.some((p) => !/favicon|404/.test(p)), problems.join("\n"));
});
