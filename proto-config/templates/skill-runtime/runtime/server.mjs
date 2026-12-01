// Skill preview server. Plain node:http — no framework and no build step, so hosting
// can restart it in well under a second when only skills/, mcp/ or prototype.json
// changed. Serves under PROTO_BASE_PATH (the proxy forwards the full public path).
import { createServer } from "node:http";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { runTurn } from "./agent.mjs";

const runtimeDir = dirname(fileURLToPath(import.meta.url));
const protoDir = dirname(runtimeDir);
const base = (process.env.PROTO_BASE_PATH || "").replace(/\/+$/, "");
const port = Number(process.env.PORT || 4000);

function readConfig() {
  try {
    return JSON.parse(readFileSync(join(protoDir, "prototype.json"), "utf8"));
  } catch {
    return {};
  }
}

function send(res, status, type, body) {
  res.writeHead(status, { "content-type": type, "cache-control": "no-store" });
  res.end(body);
}

async function readBody(req, limit = 64 * 1024) {
  let size = 0;
  const chunks = [];
  for await (const chunk of req) {
    size += chunk.length;
    if (size > limit) throw new Error("body too large");
    chunks.push(chunk);
  }
  return JSON.parse(Buffer.concat(chunks).toString("utf8") || "{}");
}

const sessions = new Map();

async function chat(req, res) {
  const { message, conversation } = await readBody(req);
  if (typeof message !== "string" || !message.trim()) return send(res, 400, "text/plain", "empty");
  res.writeHead(200, { "content-type": "text/event-stream", "cache-control": "no-store" });
  const emit = (event) => res.write(`data: ${JSON.stringify(event)}\n\n`);
  const abortController = new AbortController();
  res.on("close", () => abortController.abort());
  try {
    for await (const m of runTurn({ protoDir, prompt: message,
      resume: sessions.get(conversation), abortController })) {
      if (m.type === "system" && m.subtype === "init") sessions.set(conversation, m.session_id);
      emit(m);
    }
  } catch (err) {
    emit({ type: "error", message: String(err?.message || err) });
  }
  res.end();
}

const server = createServer(async (req, res) => {
  const url = new URL(req.url, "http://local");
  if (base && !(url.pathname === base || url.pathname.startsWith(`${base}/`))) {
    return send(res, 404, "text/plain", "not found");
  }
  const path = url.pathname.slice(base.length) || "/";
  try {
    if (req.method === "GET" && path === "/") {
      return send(res, 200, "text/html; charset=utf-8",
        readFileSync(join(runtimeDir, "public", "index.html")));
    }
    if (req.method === "GET" && path === "/api/config") {
      return send(res, 200, "application/json", JSON.stringify(readConfig()));
    }
    if (req.method === "POST" && path === "/api/chat") return await chat(req, res);
    return send(res, 404, "text/plain", "not found");
  } catch (err) {
    if (!res.headersSent) send(res, 500, "text/plain", "error");
  }
});

server.listen(port, "127.0.0.1", () => {
  console.log(`skill runtime listening on 127.0.0.1:${port}${base}`);
});
