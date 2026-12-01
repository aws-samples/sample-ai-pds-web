// Skill preview server. Plain node:http — no framework and no build step, so hosting can
// restart it in well under a second when only skills/, mcp/ or prototype.json changed.
// Serves under PROTO_BASE_PATH (the AI-PDS proxy forwards the full public path).
//
// Three panes on one page: chat, the execution steps of each turn, and the system of record
// (what the mock MCP wrote). Conversations continue per browser tab (a session id the page
// sends, see SESSION_HEADER); the records are shared by everyone using this prototype, so
// several people can carry one record forward.
import { createServer } from "node:http";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { TurnTracker } from "./log.mjs";
import * as attach from "./attachments.mjs";
import { Store, isSessionId } from "./store.mjs";
import { refreshToolsSnapshot } from "./tools-snapshot.mjs";

const runtimeDir = dirname(fileURLToPath(import.meta.url));
const MAX_MESSAGE = 8000;
// A turn's body may carry up to three converted attachments (attachments.mjs).
const MAX_CHAT_BODY = 20 * 1024 * 1024;

const STATIC = {
  "/": ["index.html", "text/html; charset=utf-8"],
  "/app.js": ["app.js", "text/javascript; charset=utf-8"],
  "/style.css": ["style.css", "text/css; charset=utf-8"],
  "/markdown.mjs": ["markdown.mjs", "text/javascript; charset=utf-8"],
  "/keys.mjs": ["keys.mjs", "text/javascript; charset=utf-8"],
  "/session.mjs": ["session.mjs", "text/javascript; charset=utf-8"],
  "/attach.mjs": ["attach.mjs", "text/javascript; charset=utf-8"],
};

const SECURITY_HEADERS = {
  "cache-control": "no-store",
  "x-content-type-options": "nosniff",
  "referrer-policy": "no-referrer",
  "content-security-policy":
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    + "connect-src 'self'; frame-ancestors 'self'; base-uri 'none'; form-action 'none'",
};

function send(res, status, type, body, headers = {}) {
  res.writeHead(status, { "content-type": type, ...SECURITY_HEADERS, ...headers });
  res.end(body);
}

const json = (res, status, body, headers) =>
  send(res, status, "application/json; charset=utf-8", JSON.stringify(body), headers);

async function readBody(req, limit = 32 * 1024) {
  let size = 0;
  const chunks = [];
  for await (const chunk of req) {
    size += chunk.length;
    if (size > limit) throw Object.assign(new Error("too large"), { status: 413 });
    chunks.push(chunk);
  }
  try {
    return JSON.parse(Buffer.concat(chunks).toString("utf8") || "{}");
  } catch {
    throw Object.assign(new Error("bad json"), { status: 400 });
  }
}

/** The caller's session: a 32-hex id the page keeps per browser tab (sessionStorage) and sends
 *  in this header. Per tab rather than per browser (a cookie would be): validation users often
 *  share one laptop or open several tabs to try several roles, and each must be its own
 *  conversation. Anything else is ignored. */
const SESSION_HEADER = "x-skill-session";

function headerSid(req) {
  const value = req.headers[SESSION_HEADER];
  return isSessionId(value) ? value : null;
}

/**
 * The request handler. `runTurn` is injected so tests can drive the server without the SDK.
 * `protoDir` is the prototype tree (the parent of runtime/).
 */
export function createApp({ protoDir, base = "", runTurn, now = () => new Date(),
  snapshotTools = false }) {
  const store = new Store(protoDir);
  let active = 0;

  async function chat(req, res) {
    const body = await readBody(req, MAX_CHAT_BODY);
    const attachments = attach.check(body.attachments);
    if (attachments.length && !store.config().attachments) return json(res, 400, { error: "attachments" });
    let message = typeof body.message === "string" ? body.message.trim() : "";
    // A file alone is a request too ("here, look at this").
    if (!message && attachments.length) message = attach.placeholder(store.settings().language);
    if (!message || message.length > MAX_MESSAGE) return json(res, 400, { error: "message" });
    const sid = headerSid(req);
    if (!sid) return json(res, 400, { error: "session" });
    if (active >= store.settings().maxConversations) {
      return json(res, 429, { error: "busy" });
    }
    active += 1;
    const recordsBefore = store.records().length;
    const tracker = new TurnTracker();
    res.writeHead(200, { "content-type": "text/event-stream", ...SECURITY_HEADERS });
    const emit = (event) => res.write(`data: ${JSON.stringify(event)}\n\n`);
    const abortController = new AbortController();
    res.on("close", () => abortController.abort());
    const started = now();
    try {
      const prompt = attachments.length
        ? attach.contentBlocks(message, attachments, store.settings().language) : message;
      const turn = await runTurn({ protoDir, prompt, resume: store.sdkSession(sid),
        abortController });
      tracker.references = turn.references ?? {};
      for await (const m of turn.messages) {
        for (const ev of tracker.observe(m)) emit(ev);
      }
    } catch (err) {
      if (!abortController.signal.aborted) emit({ type: "error", message: "turn failed" });
      console.error("turn failed:", err?.message ?? err);
    } finally {
      active -= 1;
    }
    store.setSdkSession(sid, tracker.sessionId);
    const summary = tracker.summary(Math.max(0, store.records().length - recordsBefore));
    store.appendTurn(sid, {
      at: started.toISOString(), user: message, attachments: attach.metadata(attachments),
      answer: tracker.text.join("\n\n"),
      steps: tracker.steps, summary, usage: tracker.usage, model: tracker.model,
    });
    emit({ type: "done", summary });
    res.end();
    if (snapshotTools) void refreshToolsSnapshot(protoDir);
  }

  return async function handle(req, res) {
    const url = new URL(req.url, "http://local");
    if (base && !(url.pathname === base || url.pathname.startsWith(`${base}/`))) {
      return send(res, 404, "text/plain", "not found");
    }
    const path = url.pathname.slice(base.length) || "/";
    try {
      if (req.method === "GET" && STATIC[path]) {
        const [file, type] = STATIC[path];
        return send(res, 200, type, readFileSync(join(runtimeDir, "public", file)));
      }
      if (req.method === "GET" && path === "/api/config") {
        return json(res, 200, { ...store.config(), language: store.settings().language });
      }
      if (req.method === "GET" && path === "/api/records") {
        return json(res, 200, { records: store.records() });
      }
      if (req.method === "GET" && path === "/api/history") {
        const sid = headerSid(req);
        return json(res, 200, { turns: sid ? store.turns(sid) : [] });
      }
      if (req.method === "POST" && path === "/api/chat") return await chat(req, res);
      return send(res, 404, "text/plain", "not found");
    } catch (err) {
      if (!res.headersSent) json(res, err?.status ?? 500, { error: "request" });
      else res.end();
    }
  };
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const { runTurn } = await import("./agent.mjs");
  const protoDir = dirname(runtimeDir);
  const base = (process.env.PROTO_BASE_PATH || "").replace(/\/+$/, "");
  const port = Number(process.env.PORT || 4000);
  createServer(createApp({ protoDir, base, runTurn, snapshotTools: true }))
    .listen(port, "127.0.0.1", () => {
      console.log(`skill runtime listening on 127.0.0.1:${port}${base}`);
      void refreshToolsSnapshot(protoDir, { force: true });
    });
}
