# Domain Skills Routing

## Match Known Skills

Check installed skills (`.claude/skills/`) for any that match the plan's domain. Common matches:

| Domain | Skill | When |
|--------|-------|------|
| Type safety | `type-safety` | Typed Python or C++ |
| Performance | `performance-principles` | Code where speed matters |

**Invoke matched skills now** - read their output and incorporate domain guidance into the plan.

## Discover Missing Skills

If the plan touches a domain **not covered** by the table above, use the `find-skills` skill to search for a relevant skill. If one is found, install it (without `-g` - project-local only) and incorporate its guidance into the plan. Note what was installed so the user can see it. After the plan is written, delete any one-off skills that won't be needed again.
