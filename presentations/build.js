const fs = require("fs");
const path = require("path");
const JSZip = require("jszip");
const pptxgen = require("pptxgenjs");
const React = require("react");
const { renderToStaticMarkup } = require("react-dom/server");
const sharp = require("sharp");
const fa = require("react-icons/fa");

const OUT = process.argv[2] || path.join(__dirname, "Software-Factory.pptx");
const SHOTS = path.join(__dirname, "screens");
const THEME = { name: "Software Factory", headFontFace: "Arial", bodyFontFace: "Arial", colors: {
  dk1: "1A1F26", lt1: "FFFFFF", dk2: "2A323C", lt2: "F1F3F5", accent1: "C2570C", accent2: "1F7A5C", accent3: "66707C",
  accent4: "F2A541", accent5: "B3261E", accent6: "D5DAE0", hlink: "C2570C", folHlink: "66707C" } };


(async () => {
  const pres = new pptxgen();
  const C = pres.SchemeColor;
  pres.layout = "LAYOUT_WIDE";
  pres.title = "Software Factory";
  pres.theme = { headFontFace: THEME.headFontFace, bodyFontFace: THEME.bodyFontFace };
  const footer = (color) => [{ text: { text: "Software Factory", options: { x: 0.6, y: 7.02, w: 4, h: 0.3, margin: 0, fontSize: 10, color } } }];
  const title = { placeholder: { options: { name: "title", type: "title", x: 0.6, y: 0.4, w: 12.13, h: 0.8, margin: 0, fontSize: 34, bold: true, align: "left", valign: "middle", color: C.text1 }, text: "" } };
  pres.defineSlideMaster({ title: "Content", background: { color: C.background1 }, objects: [...footer(C.accent3), title],
    slideNumber: { x: 12.23, y: 7.02, w: 0.5, h: 0.3, fontSize: 10, color: C.accent3, align: "right" } });
  pres.defineSlideMaster({ title: "Dark", background: { color: C.text1 }, objects: [
    { placeholder: { options: { name: "title", type: "title", x: 0.7, y: 2.0, w: 5.7, h: 1.5, margin: 0, fontSize: 42, bold: true, align: "left", valign: "bottom", color: C.background1 }, text: "" } },
    { placeholder: { options: { name: "body", type: "body", x: 0.7, y: 3.75, w: 5.2, h: 1.6, margin: 0, fontSize: 20, align: "left", valign: "top", color: C.accent6 }, text: "" } }] });

  const icon = async (name, color = "FFFFFF") => "image/png;base64," + (await sharp(Buffer.from(
    renderToStaticMarkup(React.createElement(fa[name], { color: "#" + color, size: "256" })))).png().toBuffer()).toString("base64");
  const badge = async (s, name, x, y, fill = C.text2, d = 0.6) => {
    s.addShape("ellipse", { x, y, w: d, h: d, fill: { color: fill }, objectName: "Icon circle " + name });
    s.addImage({ data: await icon(name), x: x + d * 0.27, y: y + d * 0.27, w: d * 0.46, h: d * 0.46, altText: "", objectName: "Icon " + name });
  };
  const text = (s, t, x, y, w, h, o = {}) => s.addText(t, { isTextBox: true, x, y, w, h, margin: 0, fontSize: 16, color: C.text1, valign: "top", align: "left", ...o });
  const card = (s, x, y, w, h, fill = C.background2) => s.addShape("roundRect", { x, y, w, h, rectRadius: 0.08, fill: { color: fill }, objectName: "Card" });
  const picture = (s, name, x, y, w, alt, ratio = 9 / 16) => s.addImage({ path: path.join(SHOTS, name + ".png"), x, y, w, h: w * ratio, altText: alt, objectName: "Screen " + path.basename(name) });
  const arrow = (s, x1, y1, x2, y2, o = {}) => s.addShape("line", { x: Math.min(x1, x2), y: Math.min(y1, y2), w: Math.abs(x2 - x1), h: Math.abs(y2 - y1),
    flipH: x2 < x1, flipV: y2 < y1, line: { color: C.accent3, width: 1.75, endArrowType: "triangle", ...o }, objectName: "Arrow" });
  let section;
  const start = (name) => { section = name; pres.addSection({ title: name }); };
  const slide = (heading, notes, master = "Content") => {
    const s = pres.addSlide({ masterName: master, sectionTitle: section });
    s.addText(heading, { placeholder: "title" });
    s.addNotes(notes);
    return s;
  };
  const sample = "Screens in this deck are the practice board with made-up tickets.";
  let s;

  start("Overview");
  s = slide("Software Factory", "This is a demo of the factory. Slides 2 to 5 say what it does, why it exists and who is in control. The rest walks through the board page by page, then how it is built and what has been tested so far. For a short version, show slides 1 to 6 and 10.", "Dark");
  s.addText("Give it a ticket that is ready. It opens a tested and reviewed merge request, and you decide what gets merged.", { placeholder: "body" });
  s.addShape("rect", { x: 6.73, y: 2.06, w: 5.99, h: 5.95 * 9 / 16 + 0.04, fill: { color: C.accent3 }, objectName: "Frame" });
  picture(s, "board", 6.75, 2.08, 5.95, "The factory's board, with tickets in columns by who has to act next");

  s = slide("Agents Do the Work, People Decide", "The whole thing on one slide. The factory takes a ticket that is ready, plans it, builds it, tests it, and opens a merge request that a second agent has reviewed. A person approves the hard plans and decides each merge.");
  const three = [["FaCogs", "What It Does", "It takes tickets that are ready and turns each one into a tested, reviewed merge request (MR).", C.text2],
    ["FaColumns", "Where You See It", "One board has every ticket on it. The first column holds the ones that are waiting for you.", C.accent2],
    ["FaUserCheck", "Who Is in Control", "People write the tickets, approve hard plans and decide each merge. The factory can't merge.", C.accent1]];
  for (const [i, [ic, head, words, fill]] of three.entries()) {
    const x = 0.6 + i * 4.14;
    card(s, x, 1.9, 3.85, 3.9); await badge(s, ic, x + 0.35, 2.25, fill, 0.8);
    text(s, head, x + 0.35, 3.3, 3.2, 0.4, { fontSize: 20, bold: true });
    text(s, words, x + 0.35, 3.85, 3.2, 1.7, { fontSize: 17 });
  }

  s = slide("Why It Was Built", "A coding agent is good at one task in a chat window. What still takes your time is everything around it: starting it, checking it, going back when a test fails, a reviewer writes something or the branch no longer merges. The factory does that part. A failed run, a comment and a conflict each wake the agent that wrote the change, so it already knows the code. If it can't tell what a reviewer wants, it asks.");
  text(s, "Working with one agent in a chat", 0.6, 1.5, 5.6, 0.4, { fontSize: 18, bold: true, color: C.accent3 });
  text(s, "With the factory", 7.15, 1.5, 5.6, 0.4, { fontSize: 18, bold: true, color: C.accent2 });
  const why = [["You start every task and watch it", "Several tickets move at once, and the board shows which ones need you"],
    ["You take the agent's word that it is done", "Fixed checks, CI and a second agent all have to pass it"],
    ["The tests fail, so you go back and paste in the log", "The ticket's agent reads the log and fixes it"],
    ["Reviewers leave comments, and you pass them on", "The agent answers each comment or makes the change"],
    ["Someone else merges first, and you sort out the conflict", "The agent takes in the new code, solves the conflict and tests again"]];
  why.forEach(([a, b], i) => {
    const y = 2.05 + i * 0.94;
    card(s, 0.6, y, 5.6, 0.76); text(s, a, 0.85, y, 5.1, 0.76, { valign: "middle", color: C.text2 });
    arrow(s, 6.35, y + 0.38, 7.0, y + 0.38);
    card(s, 7.15, y, 5.58, 0.76, C.text2); text(s, b, 7.4, y, 5.1, 0.76, { valign: "middle", color: C.background1 });
  });


  s = slide("How a Ticket Becomes a Merge", "Orange steps belong to people. Everything else runs by itself. Easy tickets skip the plan approval. After the merge request is open, a failed CI run, a comment, a review finding or a conflict wakes the same agent, which still knows how it built the change. After the merge it cleans up and notes what could go better next time.");
  const steps = [["Ready Ticket", "A person writes it", "FaPencilAlt", 1], ["Plan", "Approach, tests and risks", "FaMap", 0], ["Approve", "Only hard tickets wait", "FaUserCheck", 1],
    ["Build + Test", "In the ticket's own copy", "FaHammer", 0], ["Checks", "Fixed rules, then CI", "FaClipboardCheck", 0], ["Review", "A second agent, another model", "FaSearch", 0], ["Merge", "A person decides", "FaCodeBranch", 1]];
  for (const [i, [head, words, ic, person]] of steps.entries()) {
    const x = 0.6 + i * 1.757;
    card(s, x, 2.0, 1.5, 2.45, person ? C.accent1 : C.text2);
    await (async () => s.addImage({ data: await icon(ic), x: x + 0.55, y: 2.25, w: 0.4, h: 0.4, altText: "", objectName: "Icon " + head }))();
    text(s, head, x + 0.05, 2.85, 1.4, 0.4, { bold: true, align: "center", color: C.background1, fontSize: 15 });
    text(s, words, x + 0.1, 3.3, 1.3, 0.95, { align: "center", color: C.background1, fontSize: 12 });
    if (i < 6) arrow(s, x + 1.52, 3.22, x + 1.74, 3.22);
  }
  arrow(s, 10.13, 4.55, 10.13, 5.1, { endArrowType: "none" }); arrow(s, 10.13, 5.1, 6.62, 5.1, { endArrowType: "none" }); arrow(s, 6.62, 5.1, 6.62, 4.55);
  text(s, "Findings, comments, failed CI and conflicts wake the agent again", 5.0, 5.22, 6.8, 0.35, { fontSize: 14, color: C.accent3, align: "center" });
  card(s, 0.6, 6.05, 0.3, 0.3, C.accent1); text(s, "A person", 1.02, 6.05, 1.4, 0.3, { fontSize: 14, valign: "middle" });
  card(s, 2.5, 6.05, 0.3, 0.3, C.text2); text(s, "The factory", 2.92, 6.05, 1.6, 0.3, { fontSize: 14, valign: "middle" });
  text(s, "After the merge: clean up, and note lessons", 5.0, 6.05, 6.8, 0.3, { fontSize: 14, valign: "middle", align: "center", color: C.accent3 });


  start("Control");
  s = slide("How It Stays Under Control", "The checks are ordinary code, the reviewer is a different model in a fresh session, and the agents' own tools refuse to merge. The guard looks for restricted markings in documents and keeps marked files from the agents. It is strong protection against slips, not a guarantee: it reads text, so a marking that is only a picture can get past it.");
  const six = [["FaUserLock", "People Merge", "Agents can't merge, approve or close a ticket. Their tools refuse it."],
    ["FaClipboardCheck", "Fixed Checks", "No skipped tests, protected files changed or hidden errors. Plain code decides."],
    ["FaSearch", "Independent Review", "A second agent on another model tries to prove the change wrong."],
    ["FaEyeSlash", "Marked Files Stay Closed", "A guard checks files first and keeps marked ones from the agents."],
    ["FaHandPaper", "Halt at Any Time", "One button stops every agent. Each ticket keeps its place."],
    ["FaHistory", "A Record of Everything", "The plan, conversation, review and each run can be looked up."]];
  for (const [i, [ic, head, words]] of six.entries()) {
    const x = 0.6 + (i % 3) * 4.14, y = 1.6 + Math.floor(i / 3) * 2.6;
    card(s, x, y, 3.85, 2.3); await badge(s, ic, x + 0.3, y + 0.3, i === 0 || i === 4 ? C.accent1 : C.text2);
    text(s, head, x + 1.05, y + 0.3, 2.65, 0.6, { fontSize: 18, bold: true, valign: "middle" });
    text(s, words, x + 0.3, y + 1.1, 3.3, 1.05, { fontSize: 15 });
  }


  start("The board");
  s = slide("One Page Shows What Needs You", sample + " The board is a page in your browser. The left column is the only one you have to watch: a question to answer, a plan to approve or a merge request to merge. The top of the page counts the tickets you have claimed and the agents at work. A card on which nothing has moved for too long gets a dashed outline. Cards can be driven from the keyboard, and the red button halts every agent.");
  picture(s, "board", 0.6, 1.5, 8.6, "The board with four columns: Needs You, Working, Waiting on CI and Not Running");
  [["Needs You", "The only column to watch: questions, plans to approve and MRs to merge", C.accent1], ["Working", "An agent is building or reviewing", C.text2], ["Waiting on CI", "Tests are running. No agent is awake", C.text2], ["Not Running", "Waiting for a turn, with your reviewers, halted or failed", C.text2]].forEach(([h, w, col], i) => {
    const y = 1.5 + i * 1.23; text(s, h, 9.6, y, 3.13, 0.35, { fontSize: 18, bold: true, color: col }); text(s, w, 9.6, y + 0.38, 3.13, 0.75, { fontSize: 14 });
  });


  s = slide("Answer, Approve or Change the Plan", sample + " Click a card, then View Full Context. You see the plan, which model did which step, the conversation and the agent's changes. View Changes lets you comment on lines of the diff and send all comments at once. Tables and diagrams are drawn, not shown as code. Type a reply and press Enter, or press Approve. For a hard ticket no code is written before that.");
  picture(s, "plan", 4.13, 1.5, 8.6, "A ticket's full context, with its plan, quick replies and an Approve button");
  for (const [i, [ic, h, w]] of [["FaMap", "Read the Plan", "Approach, changes and risks, short enough for five minutes"], ["FaComment", "Just Write Back", "Your message goes straight to the ticket's agent"], ["FaUserCheck", "Approve", "Only then does a hard ticket get built"]].entries()) {
    const y = 1.6 + i * 1.6; await badge(s, ic, 0.6, y, i === 2 ? C.accent2 : C.text2);
    text(s, h, 1.4, y, 2.5, 0.6, { fontSize: 17, bold: true, valign: "middle" }); text(s, w, 1.4, y + 0.62, 2.45, 0.85, { fontSize: 14 });
  }


  s = slide("Step In When You Want To", sample + " Open Terminal in a ticket's full context shows the agent's own conversation in the page, in the agent program you use. Work with it as long as you like. If a review was running, it stops and doesn't count. When you close the terminal, the reviewer is told that you made changes with the agent, and it reads the files again from the start. The picture is a real Claude Code session in the practice board's page, about a made-up ticket. With real agents, this was tried in Claude Code on a Mac only. On the dashboard, a card on which nothing has moved for an hour gets a dashed outline and says what you can do. You can change the hour in Settings.");
  picture(s, "../claude-code", 4.13, 1.5, 8.6, "A ticket's panel with Claude Code running in it, where a person asks the agent which test would catch the bug");
  for (const [i, [ic, h, w]] of [["FaTerminal", "Open a Terminal", "Work with a ticket's agent yourself, without leaving the page"], ["FaSearch", "A Fresh Review", "The reviewer is told you made changes, and reads the files again"], ["FaHourglassHalf", "May Be Stuck", "A card stands out when nothing has moved for too long"]].entries()) {
    const y = 1.6 + i * 1.6; await badge(s, ic, 0.6, y, i === 0 ? C.accent1 : C.text2);
    text(s, h, 1.4, y, 2.6, 0.6, { fontSize: 17, bold: true, valign: "middle" }); text(s, w, 1.4, y + 0.62, 2.45, 0.85, { fontSize: 14 });
  }


  s = slide("Plan Bigger Work as Connected Tickets", sample + " In New Plan you say what you want, and an agent drafts the tickets, their order, the architecture and its open questions. You can also draw tickets yourself. Undo takes a draft back, and you can change everything by hand. Make Tickets creates them in your ticket tool. Execute Plan then claims each ticket when the ones it waits for are merged. Before you have a plan, both pages show made-up examples, marked as such.");
  picture(s, "planning", 0.6, 1.5, 7.9, "Plan Work: four tickets connected by arrows, with the plan's description beside them");
  text(s, [["Describe", "Say what you want. An agent drafts the tickets, their order and the architecture"], ["Change", "Answer its questions, edit any ticket, or draw your own"], ["Make", "The tickets are created in Jira, GitLab or GitHub"], ["Start", "Each one is claimed once those it waits for are merged"]].flatMap(([h, w], i) => [
    { text: h, options: { bold: true, fontSize: 18, color: C.accent1, breakLine: true } }, { text: w, options: { fontSize: 15, breakLine: i < 3, paraSpaceAfter: 14 } }]), 8.95, 1.5, 3.78, 4.6);


  s = slide("Run the Plan and Watch It Move", sample + " Press Start Plan on Execute Plan. The factory claims each ticket once the ones it waits for are merged, so tickets that don't depend on each other run side by side. Every box has the same color and state as its card on the dashboard. The tickets of a started plan are on the dashboard from the beginning, also those that still wait, and each card links back to its plan. Pause Plan stops it from claiming more.");
  picture(s, "execute", 0.6, 1.5, 5.95, "Execute Plan: seven tickets joined by arrows, each colored by its state, and a bar that shows how far the plan is");
  picture(s, "board", 6.78, 1.5, 5.95, "The dashboard with tickets as cards, among them one that waits for others");
  text(s, "On Execute Plan", 0.6, 5.05, 5.9, 0.35, { fontSize: 18, bold: true }); text(s, "The bar shows how far the plan is. A ticket starts once the ones before it are merged, and the rest can run side by side", 0.6, 5.45, 5.75, 0.9, { fontSize: 15 });
  text(s, "On the Dashboard", 6.78, 5.05, 5.9, 0.35, { fontSize: 18, bold: true }); text(s, "The plan's tickets are cards in the same colors. Those still waiting are listed too, and say which ticket they wait for", 6.78, 5.45, 5.75, 0.9, { fontSize: 15 });

  s = slide("Turn Problems Into Tickets", sample + " Environment Health reads AWS or a command of your own and shows how test and live systems are doing. Suggested Fixes lists what is worth a ticket. It uses no AI model for that. Make Ticket first shows open tickets that look like the same problem, then fills in the ticket for you. The AWS checks have not been used against a real account yet.");
  picture(s, "environments", 0.6, 1.5, 5.95, "Environment Health: test and live systems side by side, with what changed");
  picture(s, "fixes", 6.78, 1.5, 5.95, "Suggested Fixes: a list of problems, each with a Make Ticket button");
  text(s, "Environment Health", 0.6, 5.05, 5.9, 0.35, { fontSize: 18, bold: true }); text(s, "Test and live systems side by side, and what changed in the last day", 0.6, 5.45, 5.9, 0.6, { fontSize: 15 });
  text(s, "Suggested Fixes", 6.78, 5.05, 5.9, 0.35, { fontSize: 18, bold: true }); text(s, "Each problem worth a ticket. Open tickets about the same problem are shown first", 6.78, 5.45, 5.9, 0.6, { fontSize: 15 });


  s = slide("Ask an Agent What Is Wrong", sample + " On Environment Health, press Check Operations With an Agent, and say what to look for if you know it. The agent can only read. It isn't given the keys: the factory runs the queries itself with the keys and removes them from what comes back. The keys are kept in memory only, never in a file, so you paste them again after a restart. On Environment Settings you add environments and their checks, and paste the keys that reach them. Keys that ran out are noticed, and the page asks for new ones. None of this has been used against a real AWS account yet.");
  picture(s, "environments", 0.6, 1.5, 7.9, "Environment Health, with Check Operations With an Agent and a line that says the keys of one environment ran out");
  for (const [i, [ic, h, w]] of [["FaSearch", "Check Operations", "It reads the checks and logs, says what is wrong, and can suggest a ticket"], ["FaKey", "Paste Your Keys", "Kept in memory only. The factory uses them, and no agent is given them"], ["FaBell", "Keys That Ran Out", "The page says so, with a link to paste new ones"]].entries()) {
    const y = 1.55 + i * 1.5; await badge(s, ic, 8.9, y); text(s, h, 9.7, y, 3.03, 0.6, { fontSize: 17, bold: true, valign: "middle" }); text(s, w, 9.7, y + 0.62, 3.03, 0.8, { fontSize: 14 });
  }


  s = slide("It Looks for Work and Learns From It", sample + " Recurring tasks run on a schedule, for example to look for small debt or flaky tests, and each result waits for you. Task Ideas has ready-made ones for any repo. When an agent notices something outside its ticket, it writes a to-do. You turn it into a ticket, mark it complete or delete it. What went wrong on tickets is collected into at most one merge request a day to the factory itself, and a person reviews it like any other.");
  picture(s, "recurring", 5.13, 1.5, 7.6, "Recurring Tasks, with suggestions that wait for a decision");
  for (const [i, [ic, h, w]] of [["FaSyncAlt", "Recurring Tasks", "Work on a schedule, with ready-made ideas. You accept each result"], ["FaListUl", "To-Dos", "What agents noticed along the way. Make a ticket, mark it complete or delete it"], ["FaLightbulb", "Lessons", "What went wrong becomes one MR a day that improves the factory"]].entries()) {
    const y = 1.6 + i * 1.5; await badge(s, ic, 0.6, y); text(s, h, 1.4, y, 3.4, 0.6, { fontSize: 18, bold: true, valign: "middle" }); text(s, w, 1.4, y + 0.62, 3.4, 0.8, { fontSize: 15 });
  }

  s = slide("It Can Study a Repo First", sample + " Learn This Repo on Getting Started makes a ticket. Its agent studies how the repo is laid out, which checks matter, what hardware it needs, and how to show a change before and after. It then writes skills that fit that repo and opens a merge request with them. LEARNED.md beside the repo's profile says what was learned and from which commit, and once it is there the button reads Refresh What Was Learned. Repos that use each other can be learned together. This is new: a whole learning run has not been done yet.");
  picture(s, "learn", 4.13, 1.5, 8.6, "Getting Started, with the pop-up that picks which repos an agent should learn");
  for (const [i, [ic, h, w]] of [["FaBookOpen", "Learn This Repo", "An agent studies the code, its checks and the hardware it needs"], ["FaTools", "Its Own Skills", "It writes skills for that repo. You review them in an MR"], ["FaRedo", "Refresh", "When the repo has changed, one button has it look again"]].entries()) {
    const y = 1.6 + i * 1.6; await badge(s, ic, 0.6, y, i === 0 ? C.accent1 : C.text2); text(s, h, 1.4, y, 2.6, 0.6, { fontSize: 17, bold: true, valign: "middle" }); text(s, w, 1.4, y + 0.62, 2.45, 0.85, { fontSize: 14 });
  }

  s = slide("The Right Model for Each Step", sample + " In Settings you pick a model and an effort for triage, plan, build and review. Import Models asks your tool which models you have, and you rank them. Two switches, both off at first, can then choose for you: Pick by Difficulty gives easy tickets a cheaper model and hard ones a better one, and Save Limits moves work to another model when a limit runs low. A model that is no longer offered leaves the ranking, and the board says so once.");
  picture(s, "ranking", 4.13, 1.5, 8.6, "Settings, with the model ranking in two boxes: Imported Models and Your Ranking");
  for (const [i, [ic, h, w]] of [["FaSlidersH", "Pick by Step", "Triage, plan, build and review can each have a model"], ["FaSortAmountDown", "Rank Yours", "The best first. A model that is no longer offered drops out"], ["FaBalanceScale", "Or Let It Choose", "By how hard the ticket is, or by what is left of your limits"]].entries()) {
    const y = 1.6 + i * 1.6; await badge(s, ic, 0.6, y); text(s, h, 1.4, y, 2.5, 0.6, { fontSize: 17, bold: true, valign: "middle" }); text(s, w, 1.4, y + 0.62, 2.45, 0.85, { fontSize: 14 });
  }


  s = slide("Small Things That Save Time", "Set Up With Agent on Settings asks how you work and proposes the settings; nothing is saved until you press the button. What the team sets is locked for each person, and Settings says so. The numbers in the left panel count what you haven't read, and Mark Unread on a row puts it back. A repo can have several branches that get work, and a ticket can then have one merge request into each. Claim Overnight takes tickets by itself until the time you pick. Plans, messages and descriptions are drawn with their tables and Mermaid diagrams. Every page and button also has a key, and the tour shows all of it.");
  for (const [i, [ic, head, words]] of [["FaMagic", "Set Up With an Agent", "It proposes the settings, and you save them. Your team's are locked."], ["FaBell", "See What Is New", "Numbers in the left panel count what you haven't read."], ["FaCodeBranch", "Several Branches", "One ticket can have an MR into each main branch of a repo."],
    ["FaMoon", "Claim Overnight", "The factory takes tickets by itself until the time you pick."], ["FaProjectDiagram", "Diagrams and Tables", "Plans and messages show their Markdown and Mermaid drawings."], ["FaKeyboard", "Hot Keys and a Tour", "Work without the mouse. The tour shows every page."]].entries()) {
    const x = 0.6 + (i % 3) * 4.14, y = 1.6 + Math.floor(i / 3) * 2.6;
    card(s, x, y, 3.85, 2.3); await badge(s, ic, x + 0.3, y + 0.3, i === 0 ? C.accent1 : C.text2);
    text(s, head, x + 1.05, y + 0.3, 2.65, 0.6, { fontSize: 18, bold: true, valign: "middle" });
    text(s, words, x + 0.3, y + 1.1, 3.3, 1.05, { fontSize: 15 });
  }


  start("Behind it");
  s = slide("How It Is Built", "The supervisor is plain Python with only the standard library, and keeps its state in files rather than a database, so it can be stopped at any point and continue. It looks for news and starts or stops agents; it doesn't use an AI model itself. Each claimed ticket has its own agent session and its own clone of each repo. What an agent should do is written in markdown skills that anyone can read and change through a merge request. Ticket and code tools are adapters, so adding one doesn't change the rest.");
  const box = (h, w, x, y, bw, bh, fill, col = C.background1) => { card(s, x, y, bw, bh, fill); text(s, [{ text: h, options: { bold: true, fontSize: 17, breakLine: true } }, { text: w, options: { fontSize: 13 } }], x + 0.2, y, bw - 0.4, bh, { color: col, valign: "middle", align: "center" }); };
  box("Your tools", "Tickets: Jira, GitLab, GitHub. Code: GitLab, GitHub, Bitbucket", 0.6, 2.6, 3.1, 1.5, C.background2, C.text1);
  box("Supervisor", "Plain Python, no AI. Looks for news, wakes agents", 5.1, 2.6, 3.1, 1.5, C.text2);
  box("Board", "A page in your browser", 5.1, 1.4, 3.1, 0.75, C.accent1);
  box("Agents", "One per ticket, each in its own clone. Reviewer on another model", 9.63, 2.6, 3.1, 1.5, C.accent2);
  box("State", "Files. No database", 5.1, 4.55, 3.1, 0.75, C.background2, C.text1);
  box("Skills", "Markdown: how to plan, build, test, review", 9.63, 4.55, 3.1, 0.95, C.background2, C.text1);
  const both = { beginArrowType: "triangle" };
  arrow(s, 3.8, 3.35, 5.0, 3.35, both); arrow(s, 8.3, 3.35, 9.53, 3.35, both); arrow(s, 6.65, 2.2, 6.65, 2.55, both); arrow(s, 6.65, 4.15, 6.65, 4.5, both); arrow(s, 11.18, 4.5, 11.18, 4.15);
  text(s, "tickets, MRs, CI", 3.72, 2.95, 1.36, 0.3, { fontSize: 11, align: "center", color: C.accent3 }); text(s, "wake, halt", 8.25, 2.95, 1.33, 0.3, { fontSize: 11, align: "center", color: C.accent3 });
  [["Runs Where You Work", "On a Mac or a Linux server"], ["Sleeps Between Events", "A model is called only when an agent wakes"], ["A Profile per Repo", "How to build, test and ship each repo"]].forEach(([h, w], i) => {
    const x = 0.6 + i * 4.14; text(s, h, x, 5.95, 3.85, 0.32, { fontSize: 16, bold: true }); text(s, w, x, 6.29, 3.85, 0.4, { fontSize: 14, color: C.accent3 });
  });


  s = slide("From Practice Board to Real Tickets", "How it is started and connected. The practice board needs no settings and touches nothing real. For the real one, the token goes in the env file, never in factory.toml. The board opens Settings by itself when something is missing, and Set Up With Agent there asks the questions for you. Getting Started on the board shows what each repo still needs, and an agent can add it. In a Claude Code session in this folder, /onboard walks a new person through all of it.");
  const cmds = [["1", "Practice", "python3 -m factory try", "Made-up tickets and a tour of every page. Needs no settings"], ["2", "Connect", "python3 -m factory", "Opens the board. In Settings, an agent can set it up with you"],
    ["3", "Prepare a Repo", "Getting Started > Make Setup Ticket", "An agent adds the profile. The repo needs tests and CI"], ["4", "Claim a Ticket", "Up Next > Claim", "Then watch the Needs You column"]];
  cmds.forEach(([n, h, c, w], i) => {
    const y = 1.55 + i * 1.3;
    s.addShape("ellipse", { x: 0.6, y: y + 0.12, w: 0.7, h: 0.7, fill: { color: i === 3 ? C.accent1 : C.text2 }, objectName: "Step " + n });
    text(s, n, 0.6, y + 0.12, 0.7, 0.7, { align: "center", valign: "middle", bold: true, fontSize: 22, color: C.background1 });
    text(s, h, 1.6, y, 2.6, 0.95, { bold: true, fontSize: 20, valign: "middle" });
    card(s, 4.3, y, 4.6, 0.95, C.text1); text(s, c, 4.5, y, 4.3, 0.95, { fontFace: i < 2 ? "Courier New" : undefined, fontSize: 16, color: C.background1, valign: "middle", bold: i < 2 });
    text(s, w, 9.2, y, 3.53, 0.95, { fontSize: 15, valign: "middle" });
  });


  s = slide("A Good Ticket Gets a Good Result", "The ticket is the main thing a person gives the factory. If it isn't clear what done means, the agent stops and asks instead of guessing. The example is made up: an orchestrator that runs the jobs of a pipeline in order. Each of its three checks can be seen in a run, so the agent can tell when it is finished. Good first tickets are small, in one repo that has tests, and easy to check.");
  card(s, 0.6, 1.5, 6.6, 4.9, C.text2);
  text(s, "One failed step stops the whole pipeline", 0.95, 1.8, 5.9, 0.4, { bold: true, fontSize: 20, color: C.background1 });
  text(s, "When a step fails, the orchestrator stops every job after it, even the ones that don't use its result.", 0.95, 2.35, 5.9, 0.7, { fontSize: 17, color: C.background1 });
  text(s, "Done when", 0.95, 3.35, 5.9, 0.35, { bold: true, fontSize: 17, color: C.accent4 });
  for (const [i, words] of ["Jobs that don't need the failed step still run", "Jobs that do need it are marked as skipped", "A test runs a pipeline with one failed step"].entries()) {
    s.addImage({ data: await icon("FaCheck", "F2A541"), x: 0.98, y: 3.95 + i * 0.52, w: 0.22, h: 0.22, altText: "", objectName: "Icon check" });
    text(s, words, 1.4, 3.86 + i * 0.52, 5.5, 0.4, { fontSize: 17, valign: "middle", color: C.background1 });
  }
  text(s, "Repo: job-orchestrator", 0.95, 5.65, 5.9, 0.35, { fontSize: 17, color: C.accent6 });
  for (const [i, [ic, h, w]] of [["FaBullseye", "One Goal", "What should change, and why"], ["FaCheckSquare", "A Way to Check It", "Things a person or a test can see"], ["FaFolderOpen", "A Place to Start", "The repo, if you know it"], ["FaQuestionCircle", "If It Isn't Clear, It Asks", "An unclear ticket comes back with questions"]].entries()) {
    const y = 1.6 + i * 1.25; await badge(s, ic, 7.7, y, i === 3 ? C.accent1 : C.text2); text(s, h, 8.55, y - 0.02, 4.2, 0.35, { fontSize: 18, bold: true }); text(s, w, 8.55, y + 0.36, 4.2, 0.4, { fontSize: 15 });
  }


  s = slide("What Is Proven, and What Is Not Yet", "What has been used for real and what hasn't. One person has used the factory, on GitHub, mostly on the factory's own code. Jira was tried against a real Jira server set up for the test. GitLab, Bitbucket and AWS support is written and tested against stand-ins only. A plan of several tickets was run to its last merge on a small test repo. The guides for learning a repo are written, and a whole run hasn't been done.");
  const row = (a, b, c) => [{ text: a, options: { bold: true } }, { text: b, options: { color: { Proven: C.accent2, Tried: C.accent1, "Not Yet": C.accent3 }[b], bold: true } }, { text: c }];
  s.addTable([["Area", "Status", "What We Know"].map((t) => ({ text: t, options: { bold: true, color: C.background1, fill: { color: C.text2 } } })),
    row("Ticket to merged change", "Proven", "In daily use on GitHub, mostly on the factory's own code"), row("Independent review", "Proven", "It has found real problems before a merge"),
    row("Failed CI, comments, conflicts", "Proven", "The ticket's own agent picks them up and fixes them"), row("Plans of several tickets", "Tried", "Run to the last merge on a small test repo"),
    row("Jira", "Tried", "Against a test server, not yet a team's own"), row("GitLab, Bitbucket, AWS", "Not Yet", "Written, and tested only against stand-ins"),
    row("Learning a repo", "Not Yet", "Built, but no whole run has been done"), row("Several people on one team", "Not Yet", "Built for it, but used by one person so far"), row("A large product's code", "Not Yet", "Not tried")],
  { x: 0.6, y: 1.45, w: 12.13, colW: [4.0, 1.5, 6.63], rowH: 0.5, fontSize: 16, color: C.text1, valign: "middle", border: { type: "solid", pt: 0.75, color: C.accent6 }, margin: [0.04, 0.15, 0.04, 0.15], objectName: "Status table" });

  await pres.writeFile({ fileName: OUT });
  const from = await JSZip.loadAsync(fs.readFileSync(OUT)), to = new JSZip();
  const colors = Object.entries(THEME.colors).map(([slot, hex]) => `<a:${slot}><a:srgbClr val="${hex}"/></a:${slot}>`).join("");
  for (const [name, one] of Object.entries(from.files)) if (!one.dir) {
    let data = await one.async("nodebuffer");
    if (/^ppt\/slides\/slide\d+\.xml$/.test(name)) data = Buffer.from(data.toString("utf8").replace('id="25" name="Slide Number', 'id="9025" name="Slide Number'));
    if (name === "ppt/theme/theme1.xml") data = Buffer.from(data.toString("utf8")
      .replace(/<a:clrScheme\b[\s\S]*?<\/a:clrScheme>/, `<a:clrScheme name="${THEME.name}">${colors}</a:clrScheme>`)
      .replace(/(<a:(?:theme|fontScheme)\b[^>]*?\bname=")[^"]*"/g, `$1${THEME.name}"`));
    to.file(name, data, { createFolders: false });
  }
  fs.writeFileSync(OUT, await to.generateAsync({ type: "nodebuffer", compression: "DEFLATE" }));
  console.log("written", OUT);
})().catch((e) => { console.error(e); process.exit(1); });
