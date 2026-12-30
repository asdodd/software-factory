# Pasted keys

The keys you paste on Environment Settings are for that environment's checks and log queries. This page says what
protects them, and what doesn't.

## Where they are

- The served board takes the paste and keeps the values in its own memory. It never writes them to a file.
- The control folder remembers each environment's names and when they were set, in `environment-keys/names.json`.
- A restart of the factory or of the board forgets the values. Environment Settings then says to paste them again,
  and checks that need them say they can't tell.
- A check or a log query that needs them is started by the board with them in its environment, and gets only the
  names it needs. Pasted AWS keys also turn off your AWS config and credentials files for that command, so give the
  region in `factory.toml` or in the paste.
- Other processes of the factory ask the board over a socket that only your user can open. A request names an
  environment and a query. The answer holds what was found, with the values blanked out, and never a value.
- A check gets them only when its program is the one that was there at the paste: the `aws` program or the
  `command`, and every file its words name, byte for byte. After a change, paste them again.
- An agent is started without the names of any environment's keys, even when the factory was started from a shell
  that has them. An agent that signs in through one of those names, such as `AWS_ACCESS_KEY_ID`, loses it.
- The board writes no core file, and neither does a command it runs.

## What this doesn't protect against

Agents run as your user. These limits follow from that.

- **A running command's environment can be read.** While a check or a query runs, another program of your user can
  list its environment (`ps -E` on a Mac, `/proc/<pid>/environ` on Linux). A check runs every few minutes.
- **A program with a debugger's rights** can read the board's memory.
- **Files the pinned program loads** aren't pinned: modules a script imports, its settings files, and other programs
  it calls. Neither is what `python3 -m <module>` runs.
- **Changed factory code.** A program that can edit the factory's own folder can change what the board does after its
  next start, including with what you paste then.
- **The board's link** is in the board's log. Whoever has it can use the page as you: paste or forget keys, and
  change settings. It can't read your keys, or send them to a new program.
- **A page left open after the board stopped** sends a paste to whatever listens on that port then. Paste only on the
  page of a board that runs.
- **What a command prints** is blanked only where it holds a value as it is, not an encoded or cut one.
- **The system** may move memory to swap or to a hibernation file. Your clipboard and browser hold what you paste.
