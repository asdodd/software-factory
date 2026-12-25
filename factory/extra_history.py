"""View History, in a ticket's full context: Activity with only that ticket."""

from factory.board_tab import Extra

EXTRA = Extra(
    keys={"H": "View History, in a ticket's full context"},
    style="""
#context .bar .past { margin-left: auto; white-space: nowrap; }
#context .bar .past ~ .see { margin-left: 0; }
""",
    script="""
if (PAGES.activity) {
  const past = make("button", {type: "button", className: "past", textContent: "View History"});
  addHot(past, "H");
  context.querySelector(".bar h2").after(past);
  past.addEventListener("click", () => {
    filter.value = context.dataset.key;
    context.close();
    applyFilter();
    location.hash = "activity";
  });
}
""",
)
