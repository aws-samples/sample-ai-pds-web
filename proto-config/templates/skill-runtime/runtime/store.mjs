// What the preview keeps on disk, all under the prototype tree so the sandboxed process can
// write it: conversations (one JSONL file per browser session, archived by the web into the
// demo records), the cookie → SDK session map, and the shared records the mock MCP writes.
import { appendFileSync, existsSync, mkdirSync, readFileSync, readdirSync, writeFileSync }
  from "node:fs";
import { join } from "node:path";

const SESSION_ID = /^[a-f0-9]{32}$/;

export function isSessionId(value) {
  return typeof value === "string" && SESSION_ID.test(value);
}

export class Store {
  constructor(protoDir) {
    this.protoDir = protoDir;
    this.home = join(protoDir, ".runtime-home");
    this.conversations = join(this.home, "conversations");
    this.sessionsPath = join(this.home, "sessions.json");
    mkdirSync(this.conversations, { recursive: true });
    this.sessions = this.#readJson(this.sessionsPath, {});
  }

  #readJson(path, fallback) {
    try {
      return JSON.parse(readFileSync(path, "utf8"));
    } catch {
      return fallback;
    }
  }

  /** prototype.json (title, description, recordName, examples). */
  config() {
    const c = this.#readJson(join(this.protoDir, "prototype.json"), {});
    const str = (v, n) => (typeof v === "string" ? v.slice(0, n) : "");
    return {
      title: str(c.title, 120),
      description: str(c.description, 400),
      recordName: str(c.recordName, 120),
      examples: Array.isArray(c.examples) ? c.examples.filter((e) => typeof e === "string")
        .slice(0, 6).map((e) => e.slice(0, 200)) : [],
      // On unless the build turned it off for a task that takes no files.
      attachments: c.attachments !== false,
    };
  }

  /** runtime/settings.json, written by the web on every start. */
  settings() {
    const s = this.#readJson(join(this.protoDir, "runtime", "settings.json"), {});
    const max = Number.isInteger(s.maxConversations) && s.maxConversations > 0
      ? s.maxConversations : 4;
    return { maxConversations: max, language: s.language === "en" ? "en" : "ko" };
  }

  /** Entries the mock MCP wrote (shared by every user of this prototype). */
  records() {
    const r = this.#readJson(join(this.protoDir, "mcp", "data", "records.json"), []);
    return Array.isArray(r) ? r : [];
  }

  sdkSession(sid) {
    return this.sessions[sid] ?? null;
  }

  setSdkSession(sid, sdkSessionId) {
    if (!sdkSessionId || this.sessions[sid] === sdkSessionId) return;
    this.sessions[sid] = sdkSessionId;
    writeFileSync(this.sessionsPath, JSON.stringify(this.sessions));
  }

  appendTurn(sid, entry) {
    appendFileSync(join(this.conversations, `${sid}.jsonl`), `${JSON.stringify(entry)}\n`);
  }

  turns(sid) {
    const path = join(this.conversations, `${sid}.jsonl`);
    if (!existsSync(path)) return [];
    return readFileSync(path, "utf8").split("\n").filter(Boolean).flatMap((line) => {
      try { return [JSON.parse(line)]; } catch { return []; }
    });
  }

  conversationIds() {
    return readdirSync(this.conversations).filter((n) => n.endsWith(".jsonl"))
      .map((n) => n.slice(0, -6));
  }
}
