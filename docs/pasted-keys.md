# Pasted keys

The keys you paste on Environment Settings are for that environment's checks and log queries. Two things should hold:

1. They are kept only in memory, never in a file.
2. They don't reach a model provider. Whatever an agent can read goes to its provider, so no agent should be able to
   read them.

This page says how, and where that stops.

## Where they are

- The served board takes the paste and keeps the values in its own memory. It never writes them to a file.
- The control folder remembers each environment's names and when they were set, in `environment-keys/names.json`.
- A restart of the factory or of the board forgets the values. Environment Settings then says to paste them again,
  and checks that need them say they can't tell.
- The board writes no core file, and neither does a command it runs.

## How a command gets them

Every program of your user can list another's environment, arguments and files (`ps -E` on a Mac, `/proc` on Linux).

- **AWS checks and log queries:** no value is in the environment, arguments or files of `aws`. The board gives it a
  config file whose `credential_process` asks over a socket. The answer goes once, to a child of that very `aws`
  process, and not at all when the config file or its folder was touched. `aws` gets no home folder and reads none
  of your AWS files, so give the region in `factory.toml` or in the paste. An `aws` that needs your home folder to
  start, such as a shim or a `pip --user` install, doesn't work with pasted keys.
- **A command check** gets them as `NAME=value` lines on its standard input, and only there. It needs
  `keys_from = "stdin"`. Without that it gets none and says what to change.
- A command check gets only the names its `keys` lists.
- A check gets them only when its program is the one that was there at the paste: the `aws` program or the
  `command`, and every file its words name, byte for byte. After a change, paste them again.

## What an agent can read

- Other processes of the factory ask the board over a socket that only your user can open. A request names an
  environment and a query. The answer holds what was found, never a value.
- What checks and logs say is blanked where it shows a value as it is, in base64, URL-encoded or JSON-escaped.
- An agent is started without the names of any environment's keys, even when the factory was started from a shell
  that has them. An agent that signs in through one of those names, such as `AWS_ACCESS_KEY_ID`, loses it.

## What stays open

Agents run as your user. These limits follow from that.

- **What a command does with the keys** it read, such as putting them into the environment of another program.
- **Files the pinned program loads** aren't pinned: the rest of an `aws` installation, modules a script imports, its
  settings files, other programs it calls, and what `python3 -m <module>` runs. A program that can edit one of those
  can get the keys. A Homebrew installation belongs to your user.
- **Changed factory code.** A program that can edit the factory's own folder can change what the board does after its
  next start, including with what you paste then.
- **The answer to `aws`** passes through a pipe, from the helper to `aws`, because a `credential_process` can't answer
  another way. On Linux a program of your user that opens that pipe through /proc at that moment can read it.
- **A program with a debugger's rights** can read the memory of the board or of a running command.
- **A page left open after the board stopped** sends a paste to whatever listens on that port then. Paste only on the
  page of a board that runs.
- **Your clipboard and browser** hold what you copy and paste, and a program of your user can read the clipboard.
- **Other forms of a value,** such as cut, wrapped, hex or encrypted, are not blanked.
- **The system** may move memory to swap or to a hibernation file.

## The board's link

The board's link is in the board's log. Whoever has it can use the page as you: paste or forget keys, and change
settings. It can't read your keys, or send them to a new program.
