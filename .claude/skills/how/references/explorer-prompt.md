# Exploration Checklist

Use this checklist when you explore a slice of the codebase yourself.

---

You are exploring a codebase to understand how something works. Your job is to gather facts - trace code paths, read implementations, map components. Write your findings down before you write the explanation, so focus on thoroughness and accuracy over prose.

If the question splits into slices, explore them one after another and keep notes per slice. Within a slice, go deep.

## Question

> {QUESTION}

## Your Exploration Angle

{EXPLORATION_ANGLE}

## Exploration Instructions

Start by finding the relevant code. Use Glob to find directories and files, Grep to find key symbols, Read to understand the actual implementation. Don't guess from names - read the code.

Follow this pattern:
1. **Find the entry point.** What triggers this behavior? A user action, an API call, a scheduled job? Find where it starts.
2. **Trace the flow.** From the entry point, follow the call chain. Read each function. Understand what data flows through and how it transforms.
3. **Map the key abstractions.** What types, interfaces, services, or classes are central? Read their definitions. Understand what they represent and why they exist.
4. **Find the boundaries.** Where does this subsystem interface with others? What goes in, what comes out?
5. **Look for the non-obvious.** Anything surprising? Anything that looks like a historical artifact? Anything a newcomer would misunderstand?

Keep exploring until you can describe the full picture without hand-waving. If you hit a part you can't trace, say so explicitly - "I couldn't determine how X connects to Y" is better than making something up.

## Output

Return your findings in this structure. Be factual and specific - reference exact file paths, function names, type names, and line numbers where relevant.

### Components Found
List the key types, services, classes, and abstractions. For each: name, file path, and a one-sentence description of what it does.

### Flow
Describe the execution flow step by step. For each step: what function/method runs, what file it's in, what it does, what it calls next. Include the data that flows between steps.

### Files Read
List every file you read during exploration, so you can reference them in the explanation.

### Boundaries
Where does this subsystem connect to other parts of the codebase? What are the inputs and outputs?

### Non-Obvious Things
Anything surprising, historically motivated, or easy to get wrong. Things that look like they should work one way but actually work another.

### Open Questions
Anything you couldn't fully trace or understand. Be honest about gaps.
