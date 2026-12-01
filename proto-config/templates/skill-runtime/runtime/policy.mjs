// Tool policy for the skill preview runtime. Owned by the web (AI-PDS), never by the build
// agent: the preview is shared with outside validation users through a token link, so a
// prompt injection must never reach a shell, the file system or the network.
//
// Four layers, each enough on its own:
//   1. `tools: ['Skill']`       — the only built-in tool the CLI exposes to the model.
//   2. `disallowedTools`        — the dangerous built-ins named explicitly, in case a future
//                                 CLI adds one back to the base set.
//   3. `permissionMode: 'dontAsk'` + `canUseTool` — anything outside the allow list is denied
//                                 without asking.
//   4. A PreToolUse hook on every tool — the one gate the SDK documents as running for every
//                                 call, including ones an allow rule would auto-approve.

/** MCP server key for the prototype's mock server. Its tools appear as mcp__mock__<name>. */
export const MOCK_SERVER = "mock";
export const MOCK_PREFIX = `mcp__${MOCK_SERVER}__`;

/** Built-in tools the model may see. */
export const BUILTIN_TOOLS = ["Skill"];

/** Auto-allowed (Skill is enabled through the `skills` option). */
export const ALLOWED_TOOLS = [`${MOCK_PREFIX}*`];

/** Explicitly denied built-ins (design §4 plus their close relatives). */
export const DENIED_TOOLS = [
  "Bash", "BashOutput", "KillShell", "Read", "Write", "Edit", "MultiEdit",
  "NotebookEdit", "Glob", "Grep", "WebFetch", "WebSearch", "Task", "Agent",
  "TodoWrite", "ExitPlanMode", "ListMcpResourcesTool", "ReadMcpResourceTool",
  "LSP", "Monitor", "CronCreate", "EnterWorktree",
];

const MOCK_NAME = /^[A-Za-z0-9_-]{1,64}$/;

/** True when a tool call may run. */
export function isAllowedTool(name) {
  if (typeof name !== "string") return false;
  if (name === "Skill") return true;
  return name.startsWith(MOCK_PREFIX) && MOCK_NAME.test(name.slice(MOCK_PREFIX.length));
}

const denial = (name) => `Tool ${name} is not available in this preview.`;

/** `canUseTool` callback: allow list only, never asks. */
export async function canUseTool(name, input) {
  if (isAllowedTool(name)) return { behavior: "allow", updatedInput: input };
  return { behavior: "deny", message: denial(name) };
}

/** PreToolUse hook: deny anything outside the allow list; pass the rest on unchanged. */
export async function preToolUse(input) {
  const name = input?.tool_name;
  if (isAllowedTool(name)) return {};
  return {
    hookSpecificOutput: {
      hookEventName: "PreToolUse",
      permissionDecision: "deny",
      permissionDecisionReason: denial(name),
    },
  };
}
