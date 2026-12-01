// Turns the SDK message stream into what the preview shows and keeps: answer text, the
// execution steps (skills invoked, reference files they carried, mock tool calls with input
// and output), and a one-line summary per turn for the demo record.
import { MOCK_PREFIX, isAllowedTool } from "./policy.mjs";

const MAX_IO = 4000;

function clip(value) {
  const text = typeof value === "string" ? value : JSON.stringify(value);
  return text.length > MAX_IO ? `${text.slice(0, MAX_IO)}…` : text;
}

function resultText(content) {
  if (typeof content === "string") return content;
  if (Array.isArray(content)) {
    return content.map((c) => (c && c.type === "text" ? c.text : JSON.stringify(c))).join("\n");
  }
  return JSON.stringify(content ?? "");
}

export class TurnTracker {
  /** `references`: skill name → reference files appended to it (skills.mjs). */
  constructor(references = {}) {
    this.references = references;
    this.steps = [];
    this.byId = new Map();
    this.text = [];
    this.sessionId = null;
    this.usage = null;
    this.model = null;
    this.ok = false;
    this.denied = [];
  }

  /** One SDK message → list of client events. */
  observe(m) {
    const out = [];
    if (m.type === "system" && m.subtype === "init") {
      this.sessionId = m.session_id;
      this.model = m.model ?? null;
    } else if (m.type === "assistant") {
      for (const b of m.message?.content ?? []) {
        if (b.type === "text" && b.text) {
          this.text.push(b.text);
          out.push({ type: "text", text: b.text });
        } else if (b.type === "thinking" && typeof b.thinking === "string" && b.thinking.trim()) {
          // The model's thinking summary (options.mjs asks for `display: 'summarized'`). Shown
          // in the execution pane in order with the calls; not counted in the summary.
          const step = { id: `thinking-${this.steps.length}`, kind: "thinking", name: "thinking",
            text: clip(b.thinking.trim()) };
          this.steps.push(step);
          out.push({ type: "step", ...step });
        } else if (b.type === "tool_use") {
          const step = this.#step(b);
          this.steps.push(step);
          this.byId.set(b.id, step);
          out.push({ type: "step", ...step });
        }
      }
    } else if (m.type === "user" && Array.isArray(m.message?.content)) {
      for (const b of m.message.content) {
        if (b.type !== "tool_result") continue;
        const step = this.byId.get(b.tool_use_id);
        if (!step) continue;
        step.output = clip(resultText(b.content));
        step.isError = !!b.is_error;
        out.push({ type: "result", id: step.id, output: step.output, isError: step.isError });
      }
    } else if (m.type === "result") {
      this.ok = m.subtype === "success";
      this.usage = m.usage ?? null;
      for (const d of m.permission_denials ?? []) this.denied.push(d.tool_name);
    }
    return out;
  }

  #step(b) {
    const base = { id: b.id, name: b.name, input: clip(b.input ?? {}) };
    if (!isAllowedTool(b.name)) {
      this.denied.push(b.name);
      return { ...base, kind: "denied" };
    }
    if (b.name === "Skill") {
      const skill = typeof b.input?.skill === "string" ? b.input.skill : "";
      return { ...base, kind: "skill", skill, references: this.references[skill] ?? [] };
    }
    return { ...base, kind: "tool", tool: b.name.slice(MOCK_PREFIX.length) };
  }

  /** Summary for the demo record: skills invoked, tool calls, record writes. */
  summary(recordWrites = 0) {
    const skills = [...new Set(this.steps.filter((s) => s.kind === "skill").map((s) => s.skill))];
    return {
      skills,
      toolCalls: this.steps.filter((s) => s.kind === "tool").length,
      recordWrites,
      denied: [...new Set(this.denied)],
      ok: this.ok,
    };
  }
}
