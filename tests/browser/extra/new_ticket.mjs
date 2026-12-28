// New Ticket on Up Next: its key, the form, and the ticket it makes.
import {drive, wait} from "../page.mjs";

await drive(() => ["factory.board_sim", "--limits", "requests", "--no-open", "--port", "0", "--pace", "4", "--tickets", "5", "--max-tickets", "9"], async ({js, check, until, same, type, press, shot, problems}) => {
  await js(`window.box = document.querySelector("#new-ticket"); window.field = (name) => box.querySelector("form").elements[name];
    window.titles = () => [...document.querySelectorAll("#ready tbody tr")].map((r) => r.children[2].textContent).join("|"); true`);
  await js("document.querySelector('[data-page=ready]').click()");
  await until("Up Next is listed", "document.querySelectorAll('#ready tbody tr').length > 0");
  await press("n"); await until("N opens the form, ready to type", "box.open && document.activeElement === field('title')");
  await type("Sort <b>the</b> table");
  await press("Escape"); await same("Escape keeps the form open", "box.open", true);
  await until("it offers the repos", "field('repo').options.length > 1");
  await same("which nobody has to choose", "field('repo').selectedOptions[0].textContent + field('repo').required", "The Agent Decidesfalse");
  await same("it suggests this computer's own name", "/^[a-z0-9][a-z0-9.-]*$/.test(field('on').list.options[0].value)", true);
  await js("field('on').value = 'Docker'");
  await js("field('what').value = 'So that people find a row.'; field('done').value = 'A click sorts\\n- A second click turns it around'; field('done').focus()");
  await same("its two long fields are named as a ticket names them", "['what', 'done'].map((name) => field(name).labels[0].firstChild.textContent.trim()).join()", "Description,Acceptance Criteria");
  await shot("new-ticket");
  await press("Enter", 2);
  await until("Control and Enter makes it, and the form closes", "!box.open");
  await until("and says which computer it waits for", "/^Made SIM-\\d+. It waits for the computer docker/.test(document.querySelector('#ready [role=status]').textContent)");
  await until("it is named below the list, as text", "/Sort <b>the<\\/b> table.*It is for the computer docker/.test(document.querySelector('.left-out').textContent)");
  await press("n"); await until("another can be made", "box.open");
  await js("field('title').value = 'Sort <i>it</i>'; field('what').value = 'So.'; field('done').value = 'It sorts'; box.querySelector('form').requestSubmit()");
  await until("one for any computer is listed, as text", "titles().includes('Sort <i>it</i>')");
  await press("n"); await wait(200); await same("the next form starts empty", "field('title').value + field('what').value", "");
  check("no script errors", !problems.some((p) => !/favicon|404/.test(p)), problems.join("\n"));
});
