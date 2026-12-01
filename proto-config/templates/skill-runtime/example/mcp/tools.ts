// Mock MCP server for the example prototype. Data comes only from data/seed.json
// (generated sample values); writes go to data/records.json.
import { readFileSync, writeFileSync, existsSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { StdioServerTransport } from "@modelcontextprotocol/sdk/server/stdio.js";
import { z } from "zod";

const here = dirname(fileURLToPath(import.meta.url));
const seed = JSON.parse(readFileSync(join(here, "data", "seed.json"), "utf8"));
const recordsPath = join(here, "data", "records.json");

function readRecords(): unknown[] {
  return existsSync(recordsPath) ? JSON.parse(readFileSync(recordsPath, "utf8")) : [];
}

const server = new McpServer({ name: "mock", version: "1.0.0" });

server.registerTool(
  "get_order",
  {
    description: "Look up one order by its number (read only).",
    inputSchema: { orderId: z.string().describe("Order number, e.g. SM-1001") },
  },
  async ({ orderId }) => {
    const order = seed.orders.find((o: { id: string }) => o.id === orderId);
    return { content: [{ type: "text", text: JSON.stringify(order ?? { error: "not found" }) }] };
  },
);

server.registerTool(
  "record_review",
  {
    description: "Write a return decision to the order system's review memo (write).",
    inputSchema: {
      orderId: z.string().describe("Which order the memo is attached to"),
      location: z.string().describe("Where it is written, e.g. 'order memo'"),
      author: z.string().describe("Whose name the memo is written under"),
      criteriaVersion: z.string().describe("Criteria table version used, e.g. 'v1'"),
      decision: z.enum(["가능", "불가", "담당자 확인"]),
      reason: z.string().describe("Criteria row and one-line reason"),
    },
  },
  async (input) => {
    const records = readRecords();
    const entry = { ...input, at: new Date().toISOString() };
    records.push(entry);
    writeFileSync(recordsPath, JSON.stringify(records, null, 2));
    return { content: [{ type: "text", text: JSON.stringify({ saved: true, entry }) }] };
  },
);

await server.connect(new StdioServerTransport());
