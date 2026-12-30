// A team file in the simulator: whose value each setting has, back to the team's, a new version, a broken one, export,
// and Set Up With Agent for the environments and for importing repos.
import {appendFileSync, writeFileSync} from "node:fs";
import {dirname} from "node:path";
import {drive, wait} from "../page.mjs";

const TEAM = (model) => `[agent.models]
work = "${model}"
review = "claude-haiku-5-5"

[supervisor]
max_agents = 9

[locked]
settings = ["agent.models.review"]
`;

await drive(() => ["factory.board_sim", "--limits", "requests", "--no-open", "--port", "0", "--pace", "1"],
  async ({js, check, until, send, shot, type, press}) => {
    const row = (name) => `document.querySelector('#settings tr[data-name="${name}"]')`;
    const look = async (name, width) => {
      await send("Emulation.setDeviceMetricsOverride",
        {width, height: width < 700 ? 844 : 900, deviceScaleFactor: 1, mobile: width < 700});
      await wait(500);
      await shot(`${name}-${width}`);
    };
    const redraw = async () => {
      await js(`location.hash = ""`);
      await js(`location.hash = "settings"`);
    };
    const fits = (selector) => js(`(() => { const one = document.querySelector('${selector}');
      return one.scrollWidth <= one.clientWidth + 1; })()`);
    await js(`document.querySelector("#warning").showModal = () => {}; location.hash = "settings"`);
    await until("the settings are there", `Boolean(${row("agent.models.work")})`);
    const config = await js(`document.querySelector("#settings .note code").textContent`);
    writeFileSync(`${dirname(config)}/team.toml`, TEAM("claude-opus-5-5"));
    appendFileSync(config, `\n[team]\nfile = "team.toml"\n`);
    await redraw();
    await until("the team's file is named", `Boolean(document.querySelector("#settings .team"))`);
    await until("a locked setting says so", `${row("agent.models.review")}.innerText.includes("Locked by your team.")`);
    await until("what a team can't set is named",
      `document.querySelector("#settings .team .ignored")?.innerText.includes("supervisor.max_agents")`);
    const origin = (name) => js(`${row(name)}.querySelector(".origin")?.dataset.origin ?? ""`);
    check("what the team sets is the team's", await origin("agent.models.work") === "team");
    await js(`for (const head of document.querySelectorAll('#settings .head[aria-expanded="false"]')) head.click()`);
    check("and can't be changed", await js(`${row("agent.models.work")}.querySelector("[name]").disabled
      && ${row("agent.models.work")}.querySelector("[name]").value === "claude-opus-5-5"`));
    check("a value of one's own is said not to be used",
      await js(`${row("agent.models.work")}.innerText.includes("Your own value in factory.toml isn't used.")`));
    check("what the team leaves out can be changed",
      await js(`!${row("supervisor.max_agents")}.querySelector("[name]").disabled`));
    writeFileSync(`${dirname(config)}/team.toml`, TEAM("claude-fable-5-2"));
    await wait(1500);
    await redraw();
    await until("a new version says what changed",
      `document.querySelector("#settings .team .changed")?.innerText.includes("claude-fable-5-2")`);
    await js(`document.querySelector("#settings .team").scrollIntoView()`);
    await look("team", 1280);
    await js(`${row("agent.models.review")}.scrollIntoView({block: "center"})`);
    await look("rows", 1280);
    check("the page isn't wider than a phone", (await look("rows", 390), await fits("html")));
    await js(`document.querySelector("#settings .team").scrollIntoView()`);
    await look("team", 390);
    writeFileSync(`${dirname(config)}/team.toml`, "[agent.models\n");
    await wait(1500);
    await redraw();
    await until("a broken file keeps the last good copy",
      `document.querySelector("#settings .team .broken")?.innerText.includes("last good copy")`);
    await look("broken", 390);

    await js(`document.querySelector("#settings .export").click()`);
    await until("the file is shown", `document.querySelector("#team-export pre")?.textContent.includes("[agent.models]")`);
    check("it holds no username", await js(`!document.querySelector("#team-export pre").textContent.includes("user")`));
    await look("export", 390);
    await look("export", 1280);
    await js(`document.querySelector("#team-export [data-close]").click()`);

    const agent = `#setup-chat .turn[data-who=agent]`;
    const talk = async (what, save) => {
      await until(`${what}: the agent answers`, `document.querySelectorAll("${agent}").length === 1`);
      await until(`${what}: old and new are shown`, `Boolean(document.querySelector("#setup-chat .proposal"))`);
      check(`${what}: the button names it`, await js(`document.querySelector("#setup-chat .keep").innerText`)
        .then((said) => said.startsWith(save)));
      await look(what, 1280);
      await look(what, 390);
      check(`${what}: nothing is cut off at a phone's width`, await fits("#setup-chat .page"));
      await js(`document.querySelector("#setup-chat .keep").click()`);
      await until(`${what}: it is saved`, `!document.querySelector("#setup-chat .proposal")
        && document.querySelector("#setup-chat").innerText.includes("Saved.")`);
      await look(`${what}-saved`, 390);
      await look(`${what}-saved`, 1280);
      await js(`document.querySelector("#setup-chat [data-close]").click()`);
    };
    await js(`location.hash = "environment-settings"`);
    await until("environments have the button",
      `Boolean(document.querySelector('#environment-settings [data-ask-agent]')?.offsetParent)`);
    await look("environments-page", 1280);
    await js(`document.querySelector('#environment-settings [data-ask-agent]').click()`);
    await talk("environments", "Save Environments");
    await until("the new environment is on the page",
      `Boolean(document.querySelector('#environment-settings [data-was="Staging"]'))`);

    await redraw();
    await until("importing is beside the repos", `Boolean(document.querySelector("#settings .import-repos"))`);
    await js(`document.querySelector("#settings .import-repos").click()`);
    await until("the dialog has the button", `document.querySelector("#import-repos [data-ask-agent]").offsetParent`);
    await look("import", 390);
    await look("import", 1280);
    await js(`document.querySelector("#import-repos [data-ask-agent]").click()`);
    await talk("repos", "Save Repos");
    check("recurring tasks have none", await js(`!document.querySelector("#recurring [data-ask-agent]")`));
  }, {longest: 150});
