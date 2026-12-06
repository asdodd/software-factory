---
name: prototype
description: Build a throwaway prototype to answer a design question. Use when the user wants to sanity-check whether a state model or logic feels right before building it.
metadata:
  credits:
    author: Matt Pocock
    source: github.com/mattpocock/skills
    commit: 3e16bfa
    license: MIT, see licenses/LICENSE-mattpocock-skills
---

# Prototype

A prototype is **throwaway code that answers a question**. The question decides the shape.

## The shape

This kit prototypes **logic**: state models, transitions and data shapes. Read [LOGIC.md](LOGIC.md).

## Rules

1. **Throwaway from day one, and clearly marked as such.** Locate the prototype code close to where it will actually be used (next to the module it's prototyping for) so context is obvious, but name it so a casual reader can see it's a prototype, not production.
2. **Trivial to run.** One command: `python3 path/to/prototype.py`. Standard library only, so it runs anywhere Python does.
3. **No persistence by default.** State lives in memory. Persistence is the thing the prototype is _checking_, not something it should depend on. If the question explicitly involves a database, hit a scratch DB or a local file with a clear "PROTOTYPE, wipe me" name.
4. **Skip the polish.** No tests, no error handling beyond what makes the prototype _runnable_, no abstractions. The point is to learn something fast.
5. **Surface the state.** After every action, print the full relevant state so the user can see what changed.
6. **Capture it when done.** Fold any validated decision into the real code, then capture the prototype itself as a **primary source**: commit it to a throwaway branch, out of main, and leave a context pointer to that branch on the implementation issue. Capture the answer too (the verdict and the question it settled) in the issue or a commit. The main branch keeps only the validated decision.
