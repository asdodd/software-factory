# Condition-based waiting

For a test that passes alone and fails on a busy machine or in CI. The usual
cause is a guess about how long something takes. Wait for the thing itself.

## Find the guesses

- A fixed sleep or delay before an assertion or a next step.
- A short timeout on a wait, tuned to an idle machine.
- An assertion right after starting a thread, process, request or animation.
- Reading a file, port, element or record that other work creates.

## Replace each guess

Wait until the condition holds, with a deadline. Prefer, in this order:

1. The signal the code already gives: join the thread or process, await the
   task or future, block on the event, queue or callback, or use the test
   framework's own wait.
2. A poll of the real state, when there is no signal.

| Waiting for | Condition |
|---|---|
| An event | it is in the list of events received |
| A state | the state field has the value |
| A count | at least that many items exist |
| A file or port | it exists and is complete, or it accepts a connection |
| A UI element | it is in its final state: visible, enabled, done moving |

A poll:

```text
deadline = monotonic_now() + timeout
loop:
    result = read_the_state_again()
    if result satisfies the condition: return result
    if monotonic_now() > deadline: fail("timed out waiting for X, last saw " + result)
    pause briefly (about 10 ms)
```

- Read the state inside the loop, never a value saved before it.
- Measure with a monotonic clock, so a clock change can't end the wait.
- Make the timeout generous. A passing test never pays for it.
- Name what was awaited and what was seen in the failure message.

## When a fixed delay is right

Only when time is what is under test, such as a debounce, an interval or an
expiry. First wait for the condition that starts the clock, derive the delay
from the known timing, and give the reason the way the repo allows (a comment
or the commit message). A controllable fake clock is better still.

A test that something does not happen has no condition to wait for. Wait for a
later event that proves the chance has passed, then assert.

## Prove it

Run the test many times under load, before and after (`SKILL.md`, Phase 1). A
single pass shows nothing. A longer sleep or a retry is not a fix.

---

Adapted from `condition-based-waiting.md` in github.com/obra/superpowers
(`522986d`), Copyright (c) 2025 Jesse Vincent, MIT,
`licenses/LICENSE-superpowers`.
