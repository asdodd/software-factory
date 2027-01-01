// Start Here and First Tasks: a guide and a ticket's code are asked for once, and open as lessons.
import {drive} from "../page.mjs";

const board = (tickets) => () => ["factory.board_sim", "--limits", "requests", "--no-open", "--port", "0", "--pace", "4", "--tickets", tickets];

await drive(board("12"), async ({js, until, same, shot, check, problems}) => {
  await js(`window.rows = (page) => [...document.querySelectorAll("#" + page + " [data-row]")];
    window.go = (page) => { document.querySelector("[data-page=" + page + "]").click(); return true; };
    window.said = () => document.querySelector("#teach .lesson h3")?.textContent; true`);
  await js("go('start-here')");
  await until("each repo can have a guide", "rows('start-here').length > 1 && rows('start-here').every((r) => r.querySelector('[data-ask]'))");
  await shot("onboarding-start");
  await js("rows('start-here')[0].querySelector('button').click()");
  await until("Write Guide asks for one and shows its lesson", "location.hash === '#teach' && /I'm new to/.test(document.querySelector('#teach .lesson blockquote')?.textContent)", 200);
  await until("which gets written", "said() === 'A made-up lesson'", 200);
  await js("go('start-here')");
  await until("then the repo opens it", "rows('start-here')[0].querySelector('[data-open]')?.textContent === 'Open Lesson'", 200);
  await js("go('first-tasks')");
  await until("ready tickets that suit a first change are listed", "rows('first-tasks').length > 0 && rows('first-tasks')[0].querySelector('[data-ask]')");
  await shot("onboarding-tasks");
  await js("rows('first-tasks')[0].querySelector('button').click()");
  await until("Explain the Code asks about that ticket", "location.hash === '#teach' && /may take ticket/.test(document.querySelector('#teach .lesson blockquote')?.textContent)", 200);
  check("no script errors", !problems.some((p) => !/favicon|404/.test(p)), problems.join("\n"));
});

await drive(board("0"), async ({js, until, shot}) => {
  await js("document.querySelector('[data-page=first-tasks]').click()");
  await until("with no ready ticket an example is shown, and says so", "/This is an example/.test(document.querySelector('#first-tasks').innerText) && !document.querySelector('#first-tasks [data-row] button')");
  await shot("onboarding-example");
});
