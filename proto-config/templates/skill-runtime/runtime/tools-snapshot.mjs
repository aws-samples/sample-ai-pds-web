// Records what the mock MCP server offers (`tools/list`: names, descriptions, input schemas)
// into `.runtime-home/tools.json`. AI-PDS Web archives it and builds the handoff's MCP spec
// from it (backend handoff/skill_bundle.py), so the spec states the schemas the preview really
// served — and the web never has to run the prototype's code itself.
import { existsSync, statSync, writeFileSync, mkdirSync } from "node:fs";
import { join } from "node:path";
import { mockServer } from "./options.mjs";
import { MOCK_SERVER } from "./policy.mjs";

let lastMtime = null;

/** Refresh the snapshot when mcp/tools.ts changed since the last one. Never throws. */
export async function refreshToolsSnapshot(protoDir, { force = false, connect } = {}) {
  const entry = join(protoDir, "mcp", "tools.ts");
  if (!existsSync(entry)) return null;
  const mtime = statSync(entry).mtimeMs;
  if (!force && mtime === lastMtime) return null;
  try {
    const tools = await (connect ?? listTools)(protoDir);
    const home = join(protoDir, ".runtime-home");
    mkdirSync(home, { recursive: true });
    const snapshot = { at: new Date().toISOString(), server: MOCK_SERVER, tools };
    writeFileSync(join(home, "tools.json"), JSON.stringify(snapshot, null, 2));
    lastMtime = mtime;
    return snapshot;
  } catch (err) {
    console.error("tools snapshot failed:", err?.message ?? err);
    return null;
  }
}

async function listTools(protoDir) {
  const { Client } = await import("@modelcontextprotocol/sdk/client/index.js");
  const { StdioClientTransport } = await import("@modelcontextprotocol/sdk/client/stdio.js");
  const spec = mockServer(protoDir)[MOCK_SERVER];
  const client = new Client({ name: "aipds-tools-snapshot", version: "1.0.0" });
  await client.connect(new StdioClientTransport({ command: spec.command, args: spec.args, env: spec.env }));
  try {
    const { tools } = await client.listTools();
    return tools.map((t) => ({ name: t.name, description: t.description ?? "",
      inputSchema: t.inputSchema ?? {}, annotations: t.annotations ?? {} }));
  } finally {
    await client.close();
  }
}
