# Skill preview runtime (shared template)

The preview for prototypes whose form is `ai-tool` or `ai-tool-with-system`
(backend `aipds/proto/solution_form.py`). AI-PDS Web clones this template into a
prototype's `prototype/` before its first build session and overwrites it on every
hosting start (`aipds/proto/skill_runtime.py`). The build agent never edits it: it
writes only `skills/`, `mcp/` and `prototype.json`.

| Path | Owner | What |
|---|---|---|
| `runtime/` | web | `node:http` server, Agent SDK runner, tool policy, the three-pane page |
| `package.json`, `package-lock.json`, `.gitignore` | web | pinned dependencies (SDK, MCP SDK, zod, tsx) |
| `runtime/settings.json` | web, per start | concurrent-conversation cap, UI language |
| `skills/{name}/` | build agent | `SKILL.md` plus reference files (tables, criteria) — no scripts |
| `mcp/tools.ts`, `mcp/data/seed.json` | build agent | stdio mock MCP server (`mock`), generated sample data |
| `mcp/data/records.json` | running preview | what the mock MCP wrote — the system of record pane |
| `prototype.json` | build agent | title, description, `recordName`, example requests, `attachments` (default on) |
| `.runtime-home/` | running preview | CLI home, conversations (archived by the web as demo records) |

`example/` is a complete sample prototype used by the tests; it is not copied.

## Tool policy

Only `Skill` and `mcp__mock__*` run. Built-ins are disabled (`tools: ['Skill']`), the
dangerous ones are also listed in `disallowedTools`, the permission mode is `dontAsk`,
and `canUseTool` plus a PreToolUse hook on every tool deny anything else
(`runtime/policy.mjs`). Settings come from the project only; MCP config is strict.

## Attachments

Files attached in the chat use the Discovery chat's formats and converters: the page sends each
file to AI-PDS Web (`/__aipds/attachment` under the prototype path, behind its access cookie,
`backend/aipds/proto/preview_attachments.py`), gets back text or an image, and sends that with the
message as content blocks. Nothing is stored; the conversation log keeps names, kinds and sizes.
The first attachment in a tab asks the user to confirm the file is sample data.

## Tests

```bash
npm test                                         # policy, options, skills, server — no SDK needed
node runtime/test/live-injection.mjs <prototype>  # live, against Bedrock (needs node_modules)
```
