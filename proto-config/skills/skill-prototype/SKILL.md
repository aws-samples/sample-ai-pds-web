---
name: skill-prototype
description: Use when building a prototype whose deliverable form is a personal AI tool or an AI tool on an existing system — writing skills (SKILL.md plus reference tables), a stdio mock MCP server in mcp/tools.ts, generated seed data and prototype.json for the shared skill preview.
---

# Building a skill-form prototype

The prototype is validated in a shared preview that runs the Claude Agent SDK with **only** the
`Skill` tool and the mock MCP tools (`mcp__mock__*`). There is no shell, no file access and no web
in the preview. What you write is read from disk on every turn, so nothing needs a build.

## What to write

```
prototype/
├── prototype.json        # title, description, recordName, examples
├── skills/{name}/
│   ├── SKILL.md          # when to use it (description) and the procedure
│   └── references/*.md   # criteria tables, with a version in the title
└── mcp/
    ├── tools.ts          # stdio MCP server named "mock"
    └── data/seed.json    # generated sample data (never real data)
```

Do not touch `runtime/`, `package.json`, `package-lock.json` or `.gitignore`: they are the
template, owned by AI-PDS Web.

## With no tool connection

When the opening turn says the PM decided to validate **with no tool connection**, every input
comes from the user in chat or as an attachment. Skip `mcp/` entirely (no `tools.ts`, no seed
data) and steps 2 and 5 below; the skill works only from what the user hands over. If the spec's
Sample Interactions need data the user could not hand over — a lookup, history, a record — stop and
tell the PM before building: the form decision needs another look. `changes` then says
`Runtime form: skills only (Claude Agent SDK)`.

## Order of work

1. Read the spec. Agent Requirements become the skill, Tools become mock MCP tools, Sample
   Interactions become the scenarios you check against.
2. Write `mcp/data/seed.json` and `mcp/tools.ts` (see `references/mock-mcp.md`).
3. Write the skill (see `references/skill-writing.md`). The demo checks, task by task, whether
   the right skill was invoked — and whether none was for a request outside its scope — so the
   `description` must name the requests it is for and the ones it is not.
4. Write `prototype.json`.
5. Check the mock server starts: `cd prototype && npm ci && timeout 5 npx tsx mcp/tools.ts < /dev/null`
   exits without a stack trace. That is the whole runtime check; the preview itself is opened by the
   user from the prototypes tab.
6. Declare completion with `build_complete`; `changes` includes
   `Runtime form: skill + mock MCP (Claude Agent SDK)`, and `decisions` lists every criterion or
   threshold you chose, one per line.

## prototype.json

```json
{
  "title": "Screen title",
  "description": "One line on what the tool does",
  "recordName": "The system of record as users call it, e.g. 'Document wiki · review comments'",
  "examples": ["A request a user would really make", "Another one"],
  "attachments": true
}
```

`attachments` is on by default: validation users can attach files to a message, and the model gets
them the way the Claude apps take files — images, PDFs and text files (MD, TXT, CSV, JSON…) as
they are, Word documents as their extracted text. Excel is refused (the apps need code execution
for it, which the preview lacks), so a task built around spreadsheets should take CSV.
Set it to `false` only when the task takes no files at all. When the spec's Sample Interactions
involve a document, write the skill so it works from the attached file, and mention the file in an
example request.

Use the record name the opening turn gives, if any. Examples are 2–4 requests written the way a
user would type them at work — they are the first thing a validation user tries.
