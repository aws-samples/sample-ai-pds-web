// Tool policy for the skill preview runtime. Owned by the web (AI-PDS), not by the
// build agent: the preview is shared with outside validation users through a token
// link, so a prompt injection must never reach a shell or the file system.
//
// Three layers, each enough on its own:
//   1. `tools: ['Skill']`      — the only built-in tool the CLI exposes to the model.
//   2. `disallowedTools`       — the dangerous built-ins named explicitly, in case a
//                                future CLI adds them back to the base set.
//   3. `permissionMode: 'dontAsk'` + `canUseTool` — anything outside the allow list is
//                                denied without asking.

/** MCP server key for the prototype's mock server. Tools appear as mcp__mock__<name>. */
export const MOCK_SERVER = "mock";
export const MOCK_PREFIX = `mcp__${MOCK_SERVER}__`;

/** Built-in tools the model may see. */
export const BUILTIN_TOOLS = ["Skill"];

/** Allowed without prompting. */
export const ALLOWED_TOOLS = ["Skill", `${MOCK_PREFIX}*`];

/** Explicitly denied built-ins (design §4 plus their close relatives). */
export const DENIED_TOOLS = [
  "Bash", "BashOutput", "KillShell", "Read", "Write", "Edit", "MultiEdit",
  "NotebookEdit", "Glob", "Grep", "WebFetch", "WebSearch", "Task", "Agent",
  "TodoWrite", "ExitPlanMode", "ListMcpResourcesTool", "ReadMcpResourceTool",
];

/** True when a tool call may run. */
export function isAllowedTool(name) {
  if (typeof name !== "string") return false;
  if (name === "Skill") return true;
  return name.startsWith(MOCK_PREFIX) && name.length > MOCK_PREFIX.length;
}

/** `canUseTool` callback: allow list only, never asks. */
export async function canUseTool(name, input) {
  if (isAllowedTool(name)) return { behavior: "allow", updatedInput: input };
  return { behavior: "deny", message: `Tool ${name} is not available in this preview.` };
}
