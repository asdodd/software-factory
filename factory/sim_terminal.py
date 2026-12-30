"""Stands in for the agent program in the simulator's terminal: it shows what was typed, in colour. No model is
asked. The words "exit" and Ctrl+D end it."""

import os
import shutil
import signal
import sys
import tty

KEYS = {"\x1b[A": "Up", "\x1b[B": "Down", "\x1b[C": "Right", "\x1b[D": "Left"}
PROMPT = "\x1b[1;32m> \x1b[0m"


def say(text: str) -> None:
    sys.stdout.write(text)
    sys.stdout.flush()


def size(*_: object) -> None:
    columns, lines = shutil.get_terminal_size()
    say(f"\r\n\x1b[2mThe terminal is {columns} by {lines}.\x1b[0m\r\n{PROMPT}")


def main(argv: list[str]) -> int:
    session = argv[argv.index("--resume") + 1] if "--resume" in argv[:-1] else "none"
    say(f"\x1b[1;36mStand-in agent\x1b[0m, on the made-up conversation {session}.\r\n")
    say("No model is asked. Type something, or exit.\r\n")
    tty.setraw(sys.stdin.fileno())
    signal.signal(signal.SIGWINCH, size)
    size()
    line = ""
    while True:
        data = os.read(sys.stdin.fileno(), 4096).decode(errors="replace")
        for key, name in KEYS.items():
            data = data.replace(key, f"\x00{name}\x00")
        for i, part in enumerate(data.split("\x00")):
            if i % 2:
                say(f"\x1b[33m[{part}]\x1b[0m")
                continue
            for char in part:
                if char == "\x04" or (char == "\r" and line == "exit"):
                    say("\r\nGoodbye.\r\n")
                    return 0
                if char == "\r":
                    say(f"\r\nYou typed: \x1b[35m{line}\x1b[0m\r\n{PROMPT}")
                    line = ""
                elif char == "\x03":
                    say(f"^C\r\nInterrupted.\r\n{PROMPT}")
                    line = ""
                elif char == "\x7f" and line:
                    line = line[:-1]
                    say("\b \b")
                elif char.isprintable():
                    line += char
                    say(char)
        if not data:
            return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
