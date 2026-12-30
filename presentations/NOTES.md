# Notes for the Slides

Read this before you change `Software-Factory.pptx`. Change `build.js`, not the
PowerPoint file: the next build writes over it.

## What the Deck Is For

A demo of the factory: what it does and how it works. It asks for nothing and
isn't there to win people over.

## Rules for Every Update

- No "ask" on any slide or in the speaker notes: no pilot, no "try it with your
  team", no next step for the audience.
- No numbers about how well the factory has done (tickets merged, time to merge,
  how often it needed someone). One person made them, working alone.
- Don't say who the deck is for on the first slide.
- Capitalize the important words in every title.
- Plain wording that sounds like a person. Run new text through the `unslop`
  skill. No slogans, no "not X but Y", no lists of three for the sound of it.
- Nothing may run past the edge of a slide, the picture on the first one included.
- The board is shown in dark mode.
- Pictures come from the practice board, whose tickets are made up. Never show a
  private repo, a person's name or a real ticket.
- This repo is public, so the deck and its speaker notes are too.

## Decided for Single Slides

| Slide | Decision |
|---|---|
| Software Factory (first) | No line about managers and developers |
| Why It Was Built | Says that the agent handles merge conflicts and reviewers' comments. Leaves out "When the chat ends, its progress is lost" with its answer, and "Waiting agents still use up model requests" |
| 78 tickets merged in 7 days | Removed. Don't bring it back |
| Step In When You Want To | Its picture shows real Claude Code, not the practice board's stand-in. `claude-code.png` is kept in this folder because `screens.mjs` can't take it. A new one must talk about a made-up ticket and leave out the plan, the limits and the time zone |
| Run the Plan and Watch It Move | About how a plan is made, run and followed, and how its tickets show on the dashboard. Not about one real case |
| A Good Ticket Gets a Good Result | The example ticket is about an orchestrator that runs a pipeline's jobs |
| What Is Proven, and What Is Not Yet | In words, with no counts |
| Next: a two-week pilot | Removed. Don't bring it back |

## Make the Deck

```bash
cd presentations
npm install --no-save pptxgenjs@4 react@19 react-dom@19 react-icons@5 sharp@0.35 jszip@3
mkdir -p screens && SHOTS="$PWD/screens" node screens.mjs
node build.js Software-Factory.pptx
```

`screens.mjs` takes new pictures of the practice board with Chrome. Look at every
slide afterwards, and check that new features of the board have a place.
