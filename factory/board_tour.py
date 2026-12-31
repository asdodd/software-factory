"""The tour's steps on the board's own pages, which have no file of their own as a tab or an extra has."""

from factory.board_tab import Step, Task

FIRST = (
    Step(
        "",
        "What This Is For",
        "The goal is to turn ready tickets into tested, reviewed merge requests (MRs), while people keep "
        "the decisions. You say what should change. An agent plans, builds and tests it, and a second one"
        " reviews it. You answer questions, approve hard plans and merge. The factory never merges or "
        "closes a ticket.",
        group="The Goal",
        needs="nav",
    ),
)
LAST = (
    Step(
        "",
        "Hot Keys",
        "This lists the keys for the page you are on. ? opens it. That is all.",
        at="#keys [data-for]:not([hidden]), nav [data-keys]",
        needs="nav [data-keys]",
        group="Hot Keys",
        opens=("nav [data-keys]",),
        dialog="#keys",
    ),
)
TOUR = (
    Step(
        "board",
        "Dashboard",
        at="nav [data-page=board], main",
        order=10,
        task=Task(
            "Type a word in the filter box to find a ticket.",
            "#filter",
            on="input",
        ),
    ),
    Step(
        "board",
        "Needs You",
        "This is the only column you have to watch. An agent asked something, wants a plan approved, or "
        "has an MR ready for you to merge.",
        at='main > section:has(> h2[data-name="Needs You"])',
        order=20,
        task=Task(
            "Click any card in this column to open it.",
            'main > section:has(> h2[data-name="Needs You"]) article',
        ),
    ),
    Step(
        "board",
        "A Card",
        "An open card shows where its ticket stands and what you can do. Type an answer in its box and press Enter.",
        at="main article.open",
        needs="main article",
        order=30,
        opens=(
            'main > section:has(> h2[data-name="Needs You"]) article h3 button',
            "main article h3 button",
        ),
        unless="main article.open",
        task=Task(
            "Click a different card, or move to one with the arrow keys.",
            "main article:not(.open)",
        ),
    ),
    Step(
        "board",
        "May Be Stuck",
        "A card gets a dashed outline when nothing has moved for too long, and says what you can do. May "
        "Be Stuck in Settings says how long that is.",
        at=(
            "main article[data-stalled]",
            "nav [data-page=board]",
        ),
        needs="main article[data-stalled], nav [data-page=board]",
        order=40,
    ),
    Step(
        "board",
        "Agents Working",
        "The top of the page says how many tickets you have claimed, and how many agents work right now. "
        "A claimed ticket without an agent waits for you, for CI or for its turn.",
        at="#claimed, #at-work",
        order=50,
    ),
    Step(
        "board",
        "View Full Context",
        "A card's View Full Context opens this: the plan, which model did which step, and the whole "
        "conversation. Reply or approve at the bottom. View Changes lets you comment on lines of the "
        "diff. Open Terminal shows the agent's own conversation in the page, so you can work with it "
        "yourself. If you do that during a review, the review starts over.",
        at="#context .page",
        needs="main article",
        order=60,
        opens=(
            "main article.open button[value=context]",
            "main article h3 button",
        ),
        dialog="#context",
        task=Task(
            "Type something in the reply box. Nothing is sent until you press Enter.",
            "#context textarea[name=line]",
            on="input",
        ),
    ),
    Step(
        "board",
        "What Is New",
        "A number in this panel counts what you haven't read on a page. A click on a row marks it read. "
        "Mark Unread on the row puts it back.",
        at="nav",
        order=70,
    ),
    Step(
        "board",
        "Halt All Tickets",
        "This stops every agent. Nothing is lost, and the same button starts them again. One ticket can "
        "be halted on its card.",
        at="#all button",
        order=80,
        task=Task(
            "Click it once. It asks again before it does anything: click somewhere else to leave it.",
            "#all button",
        ),
    ),
    Step(
        "board",
        "Collapse Sidebar",
        "The panel on the left can be wide or narrow. Watch: it opens, then closes to leave more room.",
        at="nav [data-toggle]",
        needs="nav [data-toggle]",
        order=90,
        demo=True,
        task=Task(
            "Click the button to open the panel, and click it again to close it.",
            "nav [data-toggle]",
            times=2,
        ),
    ),
    Step(
        "ready",
        "Up Next",
        order=10,
        task=Task(
            "Click a column's name to sort by it.",
            "#ready th button",
        ),
    ),
    Step(
        "done",
        "Completed Tickets",
        order=10,
        task=Task(
            "Pick a result to see only those.",
            "#done [aria-label=Result]",
            on="change",
        ),
    ),
    Step(
        "recurring",
        "Recurring Tasks",
        order=10,
    ),
    Step(
        "models",
        "Model Usage",
    ),
    Step(
        "issues",
        "Factory Issues",
    ),
)
DEEPER = (
    Step(
        "board",
        "Where Cards Go",
        "A card moves between these columns as its ticket goes on. Working means an agent is busy. "
        "Waiting on CI means your tests run.",
        at='main > section:has(> h2[data-name="Working"]), main > section:has(> h2[data-name="Waiting on CI"])',
        order=10,
    ),
    Step(
        "board",
        "Card Buttons",
        "An open card can show its full context, halt the agent, hand the ticket back or release your "
        "claim. Buttons that undo work ask twice.",
        at="main article.open .calls",
        order=20,
        opens=(
            'main > section:has(> h2[data-name="Needs You"]) article h3 button',
            "main article h3 button",
        ),
        unless="main article.open",
    ),
    Step(
        "board",
        "Talking to an Agent",
        "Whatever you type here goes to the ticket's agent.",
        at="main article.open .field",
        order=30,
        opens=(
            'main > section:has(> h2[data-name="Needs You"]) article h3 button',
            "main article h3 button",
        ),
        unless="main article.open",
        task=Task(
            "Type a message. Don't press Enter unless you want to send it.",
            "main article.open input",
            on="input",
        ),
    ),
    Step(
        "board",
        "Filter",
        "Type a ticket, a repo or a word, and only what matches stays. Escape clears it.",
        at="#filter",
        order=40,
        task=Task(
            "Filter for a repo, such as billing.",
            "#filter",
            on="input",
        ),
    ),
    Step(
        "board",
        "Model Limits",
        "What is left of the limits of the models your agents use.",
        at="#limits",
        order=50,
    ),
    Step(
        "ready",
        "Claiming",
        "Claim starts an agent on a ticket. A ticket that waits for another one says which.",
        at="#ready table",
        order=10,
        task=Task(
            "Press Claim on a ticket.",
            "#ready [data-claim]:not([disabled])",
            practice=True,
        ),
    ),
    Step(
        "done",
        "Looking Back",
        "You can filter what was finished by repo, time or result.",
        at="#done [aria-label=Repo]",
        order=10,
        task=Task(
            "Show only one repo.",
            "#done [aria-label=Repo]",
            on="change",
        ),
    ),
    Step(
        "recurring",
        "Suggestions",
        "What the recurring tasks found waits for you. Make Ticket hands it to an agent, Edit rewords it "
        "and Dismiss drops it.",
        at="#recurring li[data-thing]",
        order=10,
    ),
    Step(
        "recurring",
        "Your Own Tasks",
        "Add Task sets what to look for, in which repos and how often.",
        at="#recurring [data-add]",
        order=20,
        task=Task(
            "Click Add Task to see the form, then close it.",
            "#recurring [data-add]",
        ),
    ),
    Step(
        "models",
        "Comparing Models",
        "What each model is left with, and which is the default for what.",
        at="#models table",
        task=Task(
            "Click a column's name to sort by it.",
            "#models th button",
        ),
    ),
    Step(
        "issues",
        "Checking Again",
        "Each problem says how to fix it.",
        at="#troubles [data-check]",
        task=Task(
            "Press Check Again.",
            "#troubles [data-check]",
        ),
    ),
)
