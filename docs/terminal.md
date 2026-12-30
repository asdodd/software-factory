# The terminal in the board's page

A panel with an agent's conversation has an **Open Terminal** button (hot key O): a ticket's full context, Check
of Operations, and Set Up With Agent. It opens that conversation in your agent program, inside the panel, as
`python3 -m factory attach <KEY>` does in a terminal of your computer. Ctrl+] leaves the terminal; the other keys go
to the program. Show Conversation and Show Terminal switch views and the program keeps running.

## What it runs

Only the agent program's resume command for that session. The page names a ticket or one of the two conversations,
never a command. No shell is behind it: when the program ends, the terminal ends.

- A ticket: `[agent] attach`, as `attach` builds it.
- Check of Operations and Set Up With Agent: the run's own command without its prompt, so the same tool rules hold.
  Only a command with `-p {prompt}`, as Claude Code's has, can be turned into this; other programs get no button.

## Who drives

One terminal or run at a time. If the agent is at work, the page says so and asks before it stops it. A ticket
becomes yours, and closing the panel or the terminal offers to hand it back. The other two conversations are not
run by the factory while their terminal is open.

It closes on Halt All (or a halt of that ticket), when the factory gets the ticket back, when the setting is turned
off, when the board stops, and 10 seconds after no page shows it.

## What it can't do

- **Claude Code's shell mode.** A line that starts with `!` runs in your shell, past every permission rule, and
  Claude Code has no setting that turns this off. In a ticket's terminal this is the same as in `attach`. In the
  two limited conversations the board drops `!` and Shift+Tab (which changes the permission mode) from what you
  type. That stops accidents. It is not a wall: history, menus and other ways into the program remain.
- Anyone with the board's link can type into it. It has the same token, Host and Origin checks as every action.
- No images or files can be dropped into it, and it has no audio bell.

## Turning it off

**Terminal in the Page** on Settings, or `terminal = false` under `[supervisor]` in `factory.toml`.

The terminal is drawn by [xterm.js](https://github.com/xtermjs/xterm.js) 6.0.0 and its fit add-on 0.11.0, both kept
in `factory/web/`, so it needs no internet. The simulator runs a stand-in program in it.
