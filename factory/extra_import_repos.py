"""Import Repos on Settings: pick repos from a whole group, organization or project."""

from factory.board_tab import OTHER_PAGES, Extra, Step

EXTRA = Extra(
    area=OTHER_PAGES,
    page="settings",
    keys={
        "settings": {
            "R": "Imports repos from a group or submodules",
            "O": "Imports them as branch only",
        }
    },
    style="""
.tab#settings .set .import-repos { white-space: nowrap; }
@media (max-width: 1100px) { .tab#settings .set:has(.import-repos) { flex-wrap: wrap; }
  .tab#settings .set:has(.import-repos) textarea { flex-basis: 60%; } }
dialog#import-repos { width: min(860px, 94vw); }
dialog#import-repos .where { display: flex; gap: 8px; align-items: end; }
dialog#import-repos .where label { flex: 1; margin: 0; }
dialog#import-repos .where input { width: 100%; box-sizing: border-box; }
dialog#import-repos .where button { flex: none; }
dialog#import-repos .where + p { margin: 10px 0 0; }
dialog#import-repos .told { min-height: 1.4em; margin: 10px 0; }
dialog#import-repos table { width: 100%; border-collapse: collapse; }
dialog#import-repos td, #import-repos th { padding: 6px 8px; text-align: left; border-top: 1px solid var(--line); }
dialog#import-repos td { overflow-wrap: anywhere; }
dialog#import-repos td:last-child, #import-repos th:last-child { width: 190px; }
dialog#import-repos td small { display: block; color: var(--dim); }
dialog#import-repos select { width: 100%; }
dialog#import-repos .pick { margin: 0; }
""",
    dialogs="""
<dialog id="import-repos" class="small" closedby="none" tabindex="-1"><div class="bar"><h2>Import Repos</h2>
<button type="button" data-close data-hot="X" class="x" aria-label="Close" title="Close">&times;</button></div>
<div class="page"><form class="where"><label>Group, Organization or Repo
<input name="where" required maxlength="300" spellcheck="false" autocomplete="off"
placeholder="web/apps, or its link"></label><button>Find Repos</button><p role="status" hidden></p></form>
<p><button type="button" data-ask-agent="repos" data-hot="K">Set Up With Agent</button></p>
<p class="told" aria-live="polite">Finds all repos in a group and its subgroups. For one repo, finds its submodules.</p>
<form class="pick" hidden><table><thead><tr><th>Repo</th><th><select aria-label="Set all">
<option value="">Set All To...</option><option value="use">Use</option><option value="branch">Branch Only</option>
<option value="skip">Leave Out</option></select></th></tr></thead><tbody></tbody></table>
<p>Use Branch Only for a repo that isn't yours to open MRs in, such as a subcontractor's. Its agent pushes a branch and
opens an MR only when you ask.</p>
<p role="status" hidden></p><p class="calls"><button>Save</button></p></form></div></dialog>
""",
    script="""
{
  const page = document.querySelector("#settings"), box = document.querySelector("#import-repos");
  const where = box.querySelector(".where"), pick = box.querySelector(".pick"), told = box.querySelector(".told");
  const rows = pick.querySelector("tbody"), all = pick.querySelector("[aria-label='Set all']");
  const title = box.querySelector("h2"), BESIDE = [["scope.repos", "use", "R"], ["code.branch_only", "branch", "O"]];
  let found = [], as = "use";
  /* The rows are drawn again after each change, so their buttons are put back. */
  const beside = () => {
    for (const [setting, use, hot] of BESIDE) {
      const set = page.querySelector(`[data-name="${setting}"] .set`);
      if (!set || set.closest("[data-locked]") || set.querySelector(".import-repos")) continue;
      const open = make("button", {type: "button", className: "import-repos", textContent: "Import Repos"});
      addHot(open, hot);
      open.addEventListener("click", () => start(use));
      set.append(open);
    }
  };
  new MutationObserver(beside).observe(page.querySelector(".found"), {childList: true});
  beside();

  const send = async (form, line, waiting) => {
    let said = "";
    told.textContent = waiting;
    const done = await call(form, "", line, (text) => { said = text; });
    told.textContent = said;
    return done ? said : null;
  };
  const choice = (row) => {
    const select = make("select", {ariaLabel: `What to do with ${row.name}`});
    select.append(new Option("Use", "use"), new Option("Branch Only", "branch"), new Option("Leave Out", "skip"));
    select.value = as === "branch" && !row.known && row.use === "use" ? "branch" : row.use;
    return select;
  };

  const FINDS = told.textContent;
  function start(use) {
    if (use !== as) {
      pick.hidden = true;
      where.reset();
      told.textContent = FINDS;
    }
    as = use;
    title.textContent = as === "branch" ? "Import Branch-Only Repos" : "Import Repos";
    popUp(box);
    where.elements.where.focus();
  }
  where.addEventListener("submit", (event) => {
    event.preventDefault();
    once(where, async () => {
      pick.hidden = true;
      const said = await send(where, `repos-in ${where.elements.where.value.trim()}`, "Looking...");
      if (said === null) return;
      found = JSON.parse(said);
      const fresh = found.filter((row) => !row.known).length;
      told.textContent = found.length ? `Found ${found.length}, ${fresh} of them new.` : "There are no repos there.";
      rows.replaceChildren(...found.map((row) => {
        const line = make("tr"), what = make("td"), side = make("td");
        const more = [row.path, row.archived ? "archived" : "", row.known ? "known already" : ""].filter(Boolean);
        what.append(row.name, make("small", {textContent: more.join(", ")}));
        side.append(choice(row));
        line.append(what, side);
        return line;
      }));
      all.value = "";
      pick.hidden = !found.length;
    });
  });
  all.addEventListener("change", () => {
    if (all.value) for (const select of rows.querySelectorAll("select")) select.value = all.value;
    all.value = "";
  });
  pick.addEventListener("submit", (event) => {
    event.preventDefault();
    const picked = [...rows.querySelectorAll("select")];
    const repos = found.map(({name, path}, i) => ({name, path, use: picked[i].value}))
      .filter((one, i) => found[i].known || one.use !== "skip");
    once(pick, async () => {
      if (await send(pick, `repos-add ${JSON.stringify({repos})}`, "Saving...") === null) return;
      pick.hidden = true;
      await tables.find((table) => table.page === page).load();
    });
  });
}
""",
    deeper=(
        Step(
            "settings",
            "Import Repos",
            "Beside Repos and Branch Only. Pick repos from a whole group, organization or project.",
            at="#settings .import-repos",
            needs="#import-repos",
            order=40,
            opens=("#settings [data-group]:has(.import-repos) button.head[aria-expanded=false]",),
        ),
    ),
)
