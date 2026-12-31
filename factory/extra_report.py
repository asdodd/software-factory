"""Copy Report: on Completed Tickets. Copies the shown tickets as text for an email or chat."""

from factory.board_tab import OTHER_PAGES, Extra, Step

EXTRA = Extra(
    area=OTHER_PAGES,
    page="done",
    keys={"done": {"C": "Copies the shown tickets as text"}},
    style="""
#done .report { margin-left: auto; white-space: nowrap; }
#done .report + .when { margin-left: 0; }
""",
    script="""
const copy = make("button", {type: "button", className: "report", textContent: "Copy Report"});
addHot(copy, "C");
done.querySelector(".bar .when").before(copy);

const linkOf = (cell) => cell.querySelector("a")?.href ?? "";
const many = (n, one) => `${n} ${one}${n === 1 ? "" : "s"}`;

function report() {
  const kinds = new Map();
  for (const row of done.querySelectorAll("tbody tr")) {
    if (row.hidden) continue;
    const [at, ticket, title, , repos, mrs, result] = row.children;
    const links = [...mrs.querySelectorAll("a")].map((one) => one.href);
    const line = [`- ${ticket.textContent}: ${title.textContent}`,
      `  ${at.textContent.slice(0, 10)}, ${repos.textContent}`,
      ...(links.length ? links : [linkOf(ticket)]).filter(Boolean).map((one) => `  ${one}`)].join("\\n");
    kinds.set(result.textContent, [...kinds.get(result.textContent) ?? [], line]);
  }
  return [...kinds].map(([kind, lines]) => [`${kind}: ${many(lines.length, "ticket")}`, ...lines].join("\\n"))
    .join("\\n\\n");
}

copy.addEventListener("click", async () => {
  const text = report(), count = [...done.querySelectorAll("tbody tr")].filter((row) => !row.hidden).length;
  if (!count) return say(done, "There is nothing to copy.");
  try {
    await navigator.clipboard.writeText(text);
    say(done, `Copied ${many(count, "ticket")}.`, true);
  } catch {
    say(done, "The browser did not allow copying.");
  }
});
""",
    deeper=(
        Step(
            "done",
            "Copy Report",
            "Copy Report puts what was finished on your clipboard.",
            at="#done .report",
            needs="#done .report",
            order=20,
        ),
    ),
)
