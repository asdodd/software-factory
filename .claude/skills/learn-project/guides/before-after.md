# Before and after

How to get the same output from the old and the new version, and show what differs.

## 1. Find the outputs people care about

List what leaves the program: pages, files, plots, tables, API answers, logs, messages, binaries. For each, who reads it
and what they would notice. The person's answer to "which outputs matter most" comes first, then what past MRs showed.

## 2. Find an input that shows a change

Prefer, in this order: a sample in the repo, a test fixture, a small made-up input. Never real customer data. It should
run in about a minute and pass through the code that changes most. If there is none, that is the first to-do to write.

## 3. Make it repeatable

1. Write one command that takes a checkout and an output folder.
2. Run it twice on the same commit and compare. Whatever differs is noise: times, random numbers, order, paths, hashes.
3. Fix each one at its source, such as a seed or a fixed clock. If that isn't possible, filter it out, and name it.

Two runs of one commit must compare as equal. Until they do, no difference means anything.

Then check the other way round, because "no difference" can also mean that the input never reached the change:

- Try it on a past change that is known to be visible. If nothing differs, the input is wrong, not the change.
- For something that runs over time, such as a game, a simulation or a stream, don't pick moments by the clock. Run both
  versions side by side and keep the first moment they differ.
- Compare what the reader gets, not how it was made. Two versions can take different steps to the same picture.
- When nothing differs, report how much was covered: "no difference in 10 minutes of play".

The old version is the point where the branch left its target, in a clone of its own beside the new one. Use the same
input, settings and machine for both.

## 4. Pick how to show the difference

| Output | Show |
|---|---|
| Text, JSON, logs, config | A diff of sorted, filtered output, cut to the lines that matter |
| Numbers | A table: before, after, change, and the allowed difference |
| A page or a screen | The two screenshots side by side, same size, theme and data; at a phone's width too if people use one |
| A picture or a render | Before, after, and a picture of the pixels that differ, with their share |
| A plot | Both lines in one plot, or the difference when they nearly overlap |
| Audio, video, 3D | Stills or a spectrogram at fixed points, plus a number for the difference |
| A model's answers | The same fixed questions, scored the same way, with the cases that got worse |
| Speed or memory | Follow `measures` |
| Nothing visible, such as a refactor | Proof that the output is the same: how many cases were compared, and that all are equal |

Always say how many cases were compared and how many differ, and show the worst one, not the best.

## Record

A repo skill, `show-change`, with the command, the input, the known noise and the form to use. Put a script it needs beside
it.
