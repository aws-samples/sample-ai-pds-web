// Runs one preview turn through the Claude Agent SDK (`query()`), the same harness the
// Claude-family target tools use. Skills and the mock MCP server are read from disk on every
// turn, so editing them needs no rebuild.
import { buildOptions } from "./options.mjs";

/** { messages: async iterable of SDK messages, references } for one user prompt. */
export async function runTurn({ protoDir, prompt, resume, abortController }) {
  const { query } = await import("@anthropic-ai/claude-agent-sdk");
  const { options, references } = buildOptions({ protoDir, resume, abortController });
  return { messages: query({ prompt, options }), references };
}
