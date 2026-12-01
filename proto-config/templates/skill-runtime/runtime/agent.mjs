// Runs one preview turn through the Claude Agent SDK (`query()`), the same harness the
// Claude-family target tools use. Skills and the mock MCP server are read from disk on every
// turn, so editing them needs no rebuild.
import { buildOptions } from "./options.mjs";

/** One user message as the SDK's streaming input: content blocks (text, images) instead of a
 *  plain string, so attachments reach the model without any file tool (attachments.mjs). */
async function* asMessage(content) {
  yield { type: "user", message: { role: "user", content }, parent_tool_use_id: null, session_id: "" };
}

/** { messages: async iterable of SDK messages, references } for one user prompt. `prompt` is a
 *  string, or an array of content blocks when the message carries attachments. */
export async function runTurn({ protoDir, prompt, resume, abortController }) {
  const { query } = await import("@anthropic-ai/claude-agent-sdk");
  const { options, references } = buildOptions({ protoDir, resume, abortController });
  const input = Array.isArray(prompt) ? asMessage(prompt) : prompt;
  return { messages: query({ prompt: input, options }), references };
}
