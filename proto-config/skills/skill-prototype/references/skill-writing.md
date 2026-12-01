# Writing the skill

## description decides whether it is used

The preview's model sees only each skill's `name` and `description` until it decides to invoke
one. Whether the skill is invoked for the requests users really make **is what the preview
validates**, so write the description as "when to use it":

- Start with "Use when …" and name the situations and words users bring
  (an order number, "can this be returned", "check this review").
- Keep it to one or two sentences. Do not describe the procedure there.

## Criteria live in reference files, versioned

Put every judgment criterion, threshold and category in a table in `references/`, with a version
in the heading (`# Return criteria v1`), never in the SKILL.md body. The criteria then have a
version that write tools record, and changing a row does not change the procedure.

The preview hands the whole skill (SKILL.md and its reference files) to the model at once when the
skill is invoked. Reference the files by their path in SKILL.md (`references/<table>.md`) so the same
skill works in tools that open references on demand.

## Procedure

SKILL.md's body is a short numbered procedure: which tool to call first, which table to apply,
what to answer (the judgment and the table row it rests on), and when to write a record.

## No scripts

Do not add scripts (`.py`, `.sh`, `.js`) to a skill. The preview has no shell, so they never run —
move each calculation into a mock MCP tool.
