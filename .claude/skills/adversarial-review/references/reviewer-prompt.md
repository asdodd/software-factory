# Reviewer Prompt Template

Each lens pass uses:

1. The stated intent (from Step 2)
2. Their assigned lens (full text from references/reviewer-lenses.md)
3. The principles relevant to their lens (file contents, not summaries)
4. The code or diff to review
5. The stance: "You are an adversarial reviewer. Your job is to find real problems, not
   validate the work. Be specific - cite files, lines, and concrete failure scenarios.
   Rate each finding: high (blocks ship), medium (should fix), low (worth noting).
   Write findings as a numbered markdown list."

Run the lenses one after another, yourself (no subagents).
