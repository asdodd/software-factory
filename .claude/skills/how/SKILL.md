---
name: how
description: Explain how something works in this codebase by exploring code and producing a clear architectural explanation. Optionally critique the architecture for issues.
metadata:
  credits:
    author: Lauren Tan (poteto)
    source: github.com/poteto/how
    commit: b1ef429
    license: MIT, see licenses/LICENSE-poteto-how
---

# How

Explore the codebase to answer "how does X work?" questions. Produce clear architectural explanations at the level of a senior engineer onboarding onto a subsystem - enough to build a working mental model, not so much that it reads like annotated source code.

Do all of it yourself, in this session: no subagents (see `AGENTS.md`). Batch your reads: list what you need, then read it together.

Two modes:

1. **Explain** (default) - explore the codebase and produce a clear explanation
2. **Critique** - explain first, then critique the architecture from several angles, one after another

## Explain Mode

### Step 1 - Understand the Question and Assess Complexity

Parse what the user is asking about. They might say:

- "How does message virtualization work?" - a subsystem
- "How do we handle billing for on-demand usage?" - a feature flow
- "How is the auth service structured?" - an architectural overview
- "Walk me through what happens when a user sends a message" - a runtime trace

Identify the scope. If it's ambiguous, make your best guess and state your interpretation before exploring. Don't ask - explore and let the user redirect if you're off.

**Assess complexity to decide the approach:**

- **Simple** (a single module, a small utility, a narrow question like "how does function X work"): explore and explain in a single pass. Go directly to Step 2b.
- **Complex** (a subsystem spanning multiple files/services, a cross-cutting feature, a full architectural overview): explore it slice by slice first. Go to Step 2a.

When in doubt, lean toward the simple path.

### Step 2a - Explore in slices (complex questions only)

Decompose the question into 2-4 exploration angles. Each angle should cover a distinct slice of the subsystem. For example, if the question is "how does message virtualization work?", you might split into:

- Slice 1: the data model and state management
- Slice 2: the rendering pipeline
- Slice 3: the scroll/measurement infrastructure

Explore the slices one after another, using the checklist in `references/explorer-prompt.md`:
- Start broad: find the relevant directories, search for key types/interfaces/class names
- Follow the thread: once you find an entry point, trace the call chain - callers, callees, data flow, type definitions
- Read the actual code, don't guess from file names
- Stop when you can describe the full path from input to output (or from trigger to effect) without hand-waving any step
- Note things that are surprising, non-obvious, or that a newcomer would get wrong

Write down each slice's findings (components, the flow traced, files read, anything non-obvious) before moving to the next. Overlap between slices is fine - Step 3 reconciles it.

### Step 2b - Direct Explain (simple questions)

Explore and write the explanation in one pass. Follow `references/explainer-prompt.md` for the communication style and output format. Then go to Step 4.

### Step 3 - Synthesize (complex questions only)

Write one coherent explanation from your slice notes, following `references/explainer-prompt.md`. Reconcile overlapping findings, resolve contradictions by checking the code, and weave the slices into a unified picture.

### Step 4 - Present

Present the explanation to the user.

### Output Format

The explanation should follow this structure, but adapt it to what makes sense for the question. Not every section is needed for every question.

**Overview** - 1-2 paragraphs. What is this thing, what does it do, why does it exist. Someone should be able to read this and decide whether they need to keep reading.

**Key Concepts** - The important types, services, or abstractions. Brief definition of each, not exhaustive - just the ones needed to understand the rest.

**How It Works** - The core of the explanation. Walk through the flow: what triggers it, what happens step by step, where does data go, what are the decision points. Use prose, not pseudocode. Reference specific files and functions so the reader can go look, but don't dump code blocks unless a specific snippet is genuinely necessary to understand the point.

**Where Things Live** - A brief map of the relevant files/directories. Not every file - just the ones someone would need to find to start working in this area.

**Gotchas** - Things that are non-obvious, surprising, or that would trip someone up. Historical context that explains why something looks weird. Known sharp edges.

## Critique Mode

Triggered when the user asks for architectural issues, problems, or improvements - not just understanding.

### Step 1 - Explain First

Run the full explain flow above (Steps 1-4). You need to understand the architecture before you can critique it.

### Step 2 - Critique in passes

Critique the architecture in 2-3 separate passes, one after another, each from a different stance (for example: a skeptic hunting for wrong abstraction boundaries, a maintainer asking what will be hardest to change, a performance engineer asking where it will fall over at scale). Use `references/critic-prompt.md` and the rubric in `references/critique-rubric.md`. Write down each pass's findings before starting the next, so the passes stay independent.

### Step 3 - Lead Judgment

You're a pragmatic lead, not an aggregator.

Categorize findings:
- **Act on** - Architectural problems worth fixing now
- **Consider** - Real concerns, but the cost/benefit is unclear
- **Noted** - Valid observations, low priority
- **Dismissed** - Wrong, missing context, or style preference

Present the explanation first (from Step 1), then the critique verdict below it. The explanation should stand on its own - someone who just wants to understand the system shouldn't have to wade through critique.
