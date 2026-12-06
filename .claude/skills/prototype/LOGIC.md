# Logic Prototype

A single, self-contained Python script (a **shareable demo**) that lets anyone drive a state model from a terminal menu. Use this when the question is about **business logic, state transitions, or data shape**: the kind of thing that looks reasonable on paper but only feels wrong once you push it through real cases.

Because it's one file using only the standard library, you can hand it to a non-developer (a designer, a PM, a domain expert) and let them feel the model for themselves. So it speaks their language, not the code's.

## When this is the right shape

- "I'm not sure if this state machine handles the edge case where X then Y."
- "Does this data model actually let me represent the case where..."
- "I want to feel out what the API should look like before writing it."
- Anything where someone wants to **trigger actions and watch state change**.

## Process

### 1. State the question

Before writing code, write down what state model and what question you're prototyping. One paragraph, printed when the demo starts (not just a comment). A logic prototype that answers the wrong question is pure waste, so make the question explicit so it can be checked later, whether the user is watching now or returning to it AFK.

### 2. Isolate the logic in a portable module

Put the actual logic (the bit that's answering the question) in its own section of the script, written as a small, pure module that could be lifted out and dropped into the real codebase later. The menu around it is throwaway; this module isn't.

The right shape depends on the question:

- **A pure reducer**: `reduce(state, action) -> state`. Good when actions are discrete events and state is a single value.
- **A state machine**: explicit states and transitions. Good when "which actions are even legal right now" is part of the question.
- **A small set of pure functions** over a plain data type. Good when there's no implicit current state, just transformations.
- **A class or module with a clear method surface** when the logic genuinely owns ongoing internal state.

Pick whichever shape best fits the question being asked, *not* whichever is easiest to wire to a menu. Keep it pure: no `input()`, no `print()`, no menu code reaching inside it. The menu calls into it; nothing flows the other direction. This is what makes the prototype useful past its own lifetime: once the question's answered, the validated reducer / machine / function set lifts into the real module on its own.

### 3. Build the shareable script

One file, standard library only: no packages to install, no server, so it runs with `python3 prototype.py` and survives being emailed around.

Write it for a non-developer. Every menu label is in **domain language**, not code: actions and state read like the business, not the reducer. Explain in plain words what's happening.

Lay it out top to bottom:

1. **Title and one-line explanation** of what this demo lets you explore (the question from step 1).
2. **Current state**: the full relevant state, printed as labelled fields (not a raw dict dump) after every action, so the change is visible. Where it helps, call out what just changed.
3. **Free-play menu**: one numbered option per action, always available, so anyone can poke at the model in any order.
4. **Guided walkthroughs**: a set of **scenarios**, each a menu option with a short plain-language description (the situation it sets up and what to watch for). Running one resets to a known initial state and steps through its actions, pausing for Enter between steps, so the scenario runs the same way every time.

Choose scenarios that demonstrate the awkward cases, the ones hard to reason about on paper: the happy path, a tricky edge case, an attempt at something that should be illegal.

Keep the output clean: aligned fields, blank lines between steps, nothing that competes with the state.

### 4. Hand it over

Send them the file, or open it for them. They'll run the walkthroughs and free-play whenever they get to it; the interesting moments are when they say "wait, that shouldn't be possible" or "huh, I assumed X would be different"; those are the bugs in the _idea_, which is the whole point. If they want new actions or a new scenario, add them. Prototypes evolve.

### 5. Capture the answer and the prototype

Once the prototype has answered its question, capture the answer, then capture the prototype the way the [SKILL](SKILL.md) describes. The logic-specific mapping: the validated reducer / machine / function set lifts into the real module (the decision, absorbed); the menu shell rides along to the throwaway branch that keeps the prototype as a primary source, and being one self-contained file, it stays trivially re-runnable there.

## Anti-patterns

- **Don't add tests.** A prototype that needs tests is no longer a prototype.
- **Don't wire it to the real database.** Use in-memory state unless the question is specifically about persistence.
- **Don't generalise.** No "what if we wanted to support X later." The prototype answers one question.
- **Don't blur the logic and the menu together.** If the pure module calls `input()`, `print()` or menu code, it's no longer liftable. Keep the menu as a thin shell over a pure module.
- **Don't reach for packages, a GUI toolkit, or a server.** One standard-library script the recipient runs; anything to install defeats "shareable".
- **Don't ship the menu shell into production.** The menu is optimised for being driven by hand. The logic module behind it is the bit worth keeping.
