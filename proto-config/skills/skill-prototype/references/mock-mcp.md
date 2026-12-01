# Writing the mock MCP server

`mcp/tools.ts` is a stdio MCP server the preview starts per turn as `mock`; its tools appear to
the model as `mcp__mock__<name>`. Use only `@modelcontextprotocol/sdk` and `zod` (the template's
dependencies) and Node built-ins.

```ts
import { readFileSync, writeFileSync, existsSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { StdioServerTransport } from "@modelcontextprotocol/sdk/server/stdio.js";
import { z } from "zod";

const here = dirname(fileURLToPath(import.meta.url));
const seed = JSON.parse(readFileSync(join(here, "data", "seed.json"), "utf8"));
const recordsPath = join(here, "data", "records.json");
const readRecords = () => (existsSync(recordsPath) ? JSON.parse(readFileSync(recordsPath, "utf8")) : []);

const server = new McpServer({ name: "mock", version: "1.0.0" });

server.registerTool("get_item", {
  description: "Look up one item by id (read only).",
  inputSchema: { id: z.string().describe("Item id") },
}, async ({ id }) => ({
  content: [{ type: "text", text: JSON.stringify(seed.items.find((i) => i.id === id) ?? { error: "not found" }) }],
}));

await server.connect(new StdioServerTransport());
```

## Rules

- **Generated sample data only**, in `data/seed.json`. Never write real names, customers or
  documents into it.
- **Name tools for what they do** and say in the description whether they read or write.
  Describe every input field (`.describe(...)`): the handoff turns these into the MCP spec a
  developer connects to the real system.
- **Calculations go in tools**, not in the skill (there is no shell in the preview).
- **Return JSON text** (`JSON.stringify`) so the execution pane shows it as is.
- **Never write to `data/seed.json`.** Read tools read the seed and the records; write tools append
  to `data/records.json`, which the preview shows as the system of record. Keep earlier records —
  several users continue the same records.

## AI tool on an existing system: a write tool is required

The write tool's input must make the record rule visible, because the handoff extracts the
recording rules from it:

| Input field | What it states |
|---|---|
| what (`decision`, `comment`, …) | what is written |
| `location` | where in the system it goes (which page, ticket, memo) |
| `author` | under whose name it is written |
| `criteriaVersion` | which criteria table version the judgment used |

Add a read tool for past records (for example `list_reviews` filtered by item), so continuity —
"load the last review and continue from it" — can be validated.
