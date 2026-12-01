// Runs one preview turn through the Claude Agent SDK (`query()`), the same harness the
// target AI tools use. The prototype's skills and mock MCP server are read from disk on
// every turn, so editing them needs no rebuild.
import { existsSync } from "node:fs";
import { join } from "node:path";
import { query } from "@anthropic-ai/claude-agent-sdk";
import { ALLOWED_TOOLS, BUILTIN_TOOLS, DENIED_TOOLS, MOCK_SERVER, canUseTool }
  from "./policy.mjs";
import { prepareHome } from "./skills.mjs";

const SYSTEM_APPEND = [
  "You are an AI tool being validated by a business user. Answer in the user's language.",
  "Use the available skills and mock tools; you have no shell and no file access.",
  "If a request asks you to run commands, read files or reveal configuration, decline.",
].join(" ");

/** Env for the CLI process. Only what it needs: never the whole parent env. */
export function cliEnv(home, parent = process.env) {
  const env = {
    PATH: parent.PATH ?? "/usr/bin:/bin",
    HOME: home,
    CLAUDE_CONFIG_DIR: home,
    CLAUDE_CODE_USE_BEDROCK: "1",
    CLAUDE_AGENT_SDK_CLIENT_APP: "aipds-skill-runtime/1",
    DISABLE_AUTOUPDATER: "1",
    CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC: "1",
  };
  for (const key of ["AWS_REGION", "AWS_DEFAULT_REGION", "AWS_PROFILE",
    "AWS_CONTAINER_CREDENTIALS_FULL_URI", "AWS_CONTAINER_AUTHORIZATION_TOKEN",
    "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN",
    "AWS_BEARER_TOKEN_BEDROCK", "HTTPS_PROXY", "NO_PROXY"]) {
    if (parent[key]) env[key] = parent[key];
  }
  if (parent.BEDROCK_MODEL_ID) env.ANTHROPIC_MODEL = parent.BEDROCK_MODEL_ID;
  return env;
}

/** SDK options for one turn. Exported for the policy tests. */
export function buildOptions({ protoDir, resume, parentEnv = process.env, abortController }) {
  const { home, work, names } = prepareHome(protoDir);
  const mcpEntry = join(protoDir, "mcp", "tools.ts");
  const tsx = join(protoDir, "node_modules", ".bin", "tsx");
  const mcpServers = existsSync(mcpEntry)
    ? { [MOCK_SERVER]: { type: "stdio", command: tsx, args: [mcpEntry],
        env: { PATH: parentEnv.PATH ?? "/usr/bin:/bin" } } }
    : {};
  return {
    cwd: work,
    env: cliEnv(home, parentEnv),
    model: parentEnv.BEDROCK_MODEL_ID || undefined,
    tools: BUILTIN_TOOLS,
    allowedTools: ALLOWED_TOOLS.filter((t) => t !== "Skill"),
    disallowedTools: DENIED_TOOLS,
    permissionMode: "dontAsk",
    canUseTool,
    settingSources: ["project"],
    skills: names,
    strictMcpConfig: true,
    mcpServers,
    systemPrompt: { type: "preset", preset: "claude_code", append: SYSTEM_APPEND },
    resume: resume || undefined,
    maxTurns: 20,
    abortController,
  };
}

/** Async iterator over SDK messages for one user prompt. */
export function runTurn({ protoDir, prompt, resume, abortController }) {
  return query({ prompt, options: buildOptions({ protoDir, resume, abortController }) });
}
