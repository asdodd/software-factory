// How Does This Work?: the list of lessons and its filters, a lesson's diagrams, follow-ups, saving and deleting.
import {drive} from "../page.mjs";

await drive(() => ["factory.board_sim", "--limits", "requests", "--no-open", "--port", "0", "--pace", "4", "--tickets", "5"], async ({js, check, until, same, press, shot, send, problems}) => {
  const setUp = `window.box = () => document.querySelector("#teach .lesson"); window.rows = () => [...document.querySelectorAll("#teach [data-row]")];
    window.titles = () => rows().filter((r) => !r.hidden).map((r) => r.cells[0].innerText); window.said = () => box().querySelector("h3")?.textContent;
    window.pick = (label, value) => { const s = document.querySelector("#teach [aria-label=" + label + "]"); s.value = value; s.dispatchEvent(new Event("input", {bubbles: true})); return true; };
    window.tap = (what) => { document.querySelector("#teach " + what).click(); return true; };
    window.button = (what) => box().querySelector("[data-" + what + "]"); window.follow = () => document.querySelector("#teach .follow"); true`;
  await js(setUp); await js("document.querySelector('[data-page=teach]').click()");
  await until("the lessons are listed, the newest first", "titles().join() === 'How sign-in works,How tax rates are read'");
  await same("with the topic and repos of each", "[...rows()[0].cells].slice(1, 3).map((c) => c.innerText).join(' | ')", "Security | portal, billing");
  await js("pick('Repo', 'portal')"); await same("Repo leaves the lessons that mention it", "titles().join()", "How sign-in works");
  await js("pick('Repo', 'billing')"); await same("also as one of several", "titles().length", 2);
  await js("pick('Topic', 'Data')"); await same("and Topic narrows it", "titles().join()", "How tax rates are read");
  await js("pick('Repo', ''); pick('Topic', '')"); await shot("teach-list");
  await js("tap('.open')"); await until("a title opens its lesson in a tab", "said() === 'How sign-in works' && !box().closest('.panel').hidden");
  await until("with a diagram across the repos, one inside, and the flow", "box().querySelectorAll('figure').length === 3 && box().querySelectorAll('figure .drawing svg').length >= 1", 300);

  await until("a lesson says its code has changed", "/Code Changed[\\s\\S]*portal: auth\\.py/.test(box().innerText) && button('refresh')");
  await same("and the files it names link to what was read", "box().querySelector('a[href*=\"/blob/\"]').href.endsWith('/auth.py')", true);
  await shot("teach-changed");

  await press("f"); await same("F goes to the follow-up", "document.activeElement.getAttribute('aria-label')", "Follow-up Question");
  await send("Input.insertText", {text: "And sign-out?"}); await press("Enter");
  await until("the answer comes, and updates a page that isn't saved", "/rewritten after a follow-up/.test(box().innerText) && /A made-up reply/.test(box().innerText) && !button('add')", 200);

  await js("button('save').click()"); await until("Save Page marks it saved", "box().querySelector('.saved') && !button('save') && /is saved/.test(follow().innerText)");
  await js("follow().querySelector('textarea').value = 'And passwords?'; follow().requestSubmit()");
  await until("after that an answer stays below the page, with Add to Page", "button('add') && box().querySelectorAll('.asked').length === 2", 200);
  await same("and the page is as it was saved", "said() + /rewritten after a follow-up/.test(box().innerText)", "A made-up lessontrue");
  await shot("teach-saved");
  await js("button('add').click()"); await until("until the person adds it", "/now holds what the follow-up taught/.test(box().innerText) && !button('add')", 200);
  await js("button('refresh').click()"); await same("Refresh asks before replacing a saved page", "button('refresh').textContent", "Click Again to Replace Saved Page");
  await js("button('refresh').click()"); await until("then writes it again, and the flag goes", "/written again from the code/.test(box().innerText) && !button('refresh') && box().querySelector('.saved')", 200);

  await send("Page.reload"); await new Promise((done) => setTimeout(done, 1500)); await js(setUp);
  await until("the open lesson is still open after a reload", "said() === 'A made-up lesson' && follow() && !box().closest('.panel').hidden");
  await js("tap('[data-show=list]')"); await same("All Lessons goes back to the list", "rows().length + String(box().closest('.panel').hidden)", "2true");
  await js("tap('.ask-teach textarea')"); await press("a"); await send("Input.insertText", {text: "How are invoices numbered?"}); await press("Enter");
  await until("a new question opens its own tab", "box().querySelector('blockquote')?.textContent === 'How are invoices numbered?' && rows().length === 3");
  await until("and its answer comes by itself", "said() === 'A made-up lesson' && box().innerText.includes('No agent read anything')", 200);
  await js("button('forget').click()"); await same("Delete asks first", "button('forget').textContent", "Click Again to Delete");
  await js("button('forget').click()"); await until("then goes back to the list without it", "rows().length === 2 && box().closest('.panel').hidden");
  await js("tap('.open')"); await until("the next one opens", "button('forget') && !box().closest('.panel').hidden");
  await js("button('forget').click()"); await js("button('forget').click()"); await until("one is left", "rows().length === 1");
  await js("tap('.open')"); await until("it opens", "button('forget') && !box().closest('.panel').hidden");
  await js("button('forget').click()"); await js("button('forget').click()");
  await until("with none left an example is shown, and says so", "titles().join() === 'Example: How booking an appointment works' && /This is an example/.test(document.querySelector('#teach .list').innerText)");
  await js("tap('.open')"); await until("it opens like a lesson, with its diagrams", "said()?.startsWith('Example:') && /This is an example/.test(box().innerText) && box().querySelectorAll('figure').length === 3", 300);
  await same("and nothing in it can be acted on", "String(Boolean(button('save') || button('forget') || button('add'))) + follow().hidden", "falsetrue");
  await shot("teach-example");
  check("no script errors", !problems.some((p) => !/favicon|404/.test(p)), problems.join("\n"));
});
