# To-dos: Keep tokens safe on a shared board

- Ticket: none
- Repos: [software-factory](https://github.com/asdodd/software-factory)
- MR: branch `ai/exp-todo-notes`
- Written: 2026-12-27

## Tie each token to the address it was given for

**What to do:** Remember the host each token was set up with. When a tool's address changes to another host in Settings, don't send the token there until the person confirms it on the machine itself, with a command in the terminal.

**Why it matters:** A token goes to whatever address the settings name, and anyone who can open the board can change that address.

**Why not in the ticket:** It came up in a review of the whole board, after the settings page was built.

**Where:** factory/tab_settings.py, factory/knobs.py, factory/remote.py, factory/services.py

**Done when:** A test changes a tool's address to another host through the board, and no request there carries the token until the change is confirmed in the terminal.

**Kind:** debt

## Offer a board link that can only look

**What to do:** Give the board a second link that shows every page but refuses each change, for people who only follow along.

**Why it matters:** Today there is one link, and whoever has it can do everything, such as halting tickets or changing settings.

**Why not in the ticket:** One person uses each board for now.

**Where:** factory/board.py, factory/board_page.py

**Done when:** With the second link every page loads, every change is refused by the server, and the buttons for changes are not shown.

**Kind:** idea
