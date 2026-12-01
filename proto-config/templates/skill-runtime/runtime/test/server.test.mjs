// The preview server with a fake turn (no SDK, no model).
import { test } from "node:test";
import assert from "node:assert/strict";
import { createServer } from "node:http";
import { readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { createApp } from "../server.mjs";
import { makePrototype } from "./helpers.mjs";

const BASE = "/proto/p/s";

function fakeTurn({ gate } = {}) {
  return async ({ protoDir, prompt }) => ({
    references: { "return-check": ["references/criteria.md"] },
    messages: (async function* () {
      yield { type: "system", subtype: "init", session_id: "sdk-1", model: "m" };
      if (gate) await gate;
      yield { type: "assistant", message: { content: [
        { type: "tool_use", id: "a", name: "Skill", input: { skill: "return-check" } },
        { type: "tool_use", id: "b", name: "mcp__mock__record_review", input: { orderId: "SM-1001" } }] } };
      const records = join(protoDir, "mcp", "data", "records.json");
      writeFileSync(records, JSON.stringify([{ orderId: "SM-1001", decision: "가능" }]));
      yield { type: "user", message: { content: [
        { type: "tool_result", tool_use_id: "b", content: [{ type: "text", text: "{\"saved\":true}" }] }] } };
      yield { type: "assistant", message: { content: [{ type: "text", text: `답: ${prompt}` }] } };
      yield { type: "result", subtype: "success", usage: { input_tokens: 3, output_tokens: 5 } };
    })(),
  });
}

async function serve(protoDir, runTurn) {
  const server = createServer(createApp({ protoDir, base: BASE, runTurn }));
  await new Promise((r) => server.listen(0, "127.0.0.1", r));
  const url = `http://127.0.0.1:${server.address().port}${BASE}`;
  return { url, close: () => new Promise((r) => server.close(r)) };
}

function events(text) {
  return text.split("\n\n").filter((l) => l.startsWith("data: ")).map((l) => JSON.parse(l.slice(6)));
}

test("a turn streams steps and text, keeps the conversation and counts record writes", async () => {
  const protoDir = makePrototype();
  const { url, close } = await serve(protoDir, fakeTurn());
  try {
    const res = await fetch(`${url}/api/chat`, { method: "POST",
      headers: { "content-type": "application/json" }, body: JSON.stringify({ message: "SM-1001?" }) });
    assert.equal(res.status, 200);
    const cookie = res.headers.get("set-cookie");
    assert.match(cookie, /^skill_sid=[a-f0-9]{32}; Path=\/proto\/p\/s; HttpOnly; SameSite=Lax$/);
    const evs = events(await res.text());
    const step = evs.find((e) => e.type === "step" && e.kind === "skill");
    assert.deepEqual(step.references, ["references/criteria.md"]);
    assert.ok(evs.some((e) => e.type === "result" && e.output.includes("saved")));
    const done = evs.at(-1);
    assert.deepEqual(done.summary, { skills: ["return-check"], toolCalls: 1, recordWrites: 1,
      denied: [], ok: true });
    const sid = cookie.split(";")[0];
    const history = await (await fetch(`${url}/api/history`, { headers: { cookie: sid } })).json();
    assert.equal(history.turns.length, 1);
    assert.equal(history.turns[0].answer, "답: SM-1001?");
    assert.deepEqual(history.turns[0].usage, { input_tokens: 3, output_tokens: 5 });
    const sessions = JSON.parse(readFileSync(join(protoDir, ".runtime-home", "sessions.json"), "utf8"));
    assert.equal(sessions[sid.split("=")[1]], "sdk-1");
    const records = await (await fetch(`${url}/api/records`)).json();
    assert.equal(records.records[0].orderId, "SM-1001");
  } finally {
    await close();
  }
});

test("the next turn resumes the same SDK session", async () => {
  const protoDir = makePrototype();
  const seen = [];
  const turn = fakeTurn();
  const { url, close } = await serve(protoDir, async (args) => { seen.push(args.resume); return turn(args); });
  try {
    const first = await fetch(`${url}/api/chat`, { method: "POST", body: JSON.stringify({ message: "a" }) });
    const sid = first.headers.get("set-cookie").split(";")[0];
    await first.text();
    await (await fetch(`${url}/api/chat`, { method: "POST", headers: { cookie: sid },
      body: JSON.stringify({ message: "b" }) })).text();
    assert.deepEqual(seen, [null, "sdk-1"]);
  } finally {
    await close();
  }
});

test("conversations over the cap get 429 instead of waiting", async () => {
  const protoDir = makePrototype();
  writeFileSync(join(protoDir, "runtime", "settings.json"), JSON.stringify({ maxConversations: 1 }));
  let release;
  const gate = new Promise((r) => { release = r; });
  const { url, close } = await serve(protoDir, fakeTurn({ gate }));
  try {
    const first = fetch(`${url}/api/chat`, { method: "POST", body: JSON.stringify({ message: "a" }) });
    await new Promise((r) => setTimeout(r, 50));
    const second = await fetch(`${url}/api/chat`, { method: "POST", body: JSON.stringify({ message: "b" }) });
    assert.equal(second.status, 429);
    release();
    assert.equal((await first).status, 200);
  } finally {
    release();
    await close();
  }
});

test("config comes from prototype.json and settings.json", async () => {
  const protoDir = makePrototype();
  writeFileSync(join(protoDir, "runtime", "settings.json"), JSON.stringify({ language: "en" }));
  const { url, close } = await serve(protoDir, fakeTurn());
  try {
    const config = await (await fetch(`${url}/api/config`)).json();
    assert.equal(config.title, "샘플몰 반품 판정 도우미");
    assert.equal(config.recordName, "주문 관리 시스템 · 반품 판정 메모");
    assert.equal(config.examples.length, 2);
    assert.equal(config.language, "en");
  } finally {
    await close();
  }
});

test("pages carry a strict CSP; paths outside the base are 404; bad input is 400", async () => {
  const protoDir = makePrototype();
  const { url, close } = await serve(protoDir, fakeTurn());
  try {
    const page = await fetch(`${url}/`);
    assert.equal(page.status, 200);
    assert.match(page.headers.get("content-security-policy"), /script-src 'self'/);
    assert.equal((await fetch(url.replace(BASE, "/elsewhere/"))).status, 404);
    assert.equal((await fetch(`${url}/api/chat`, { method: "POST", body: "{" })).status, 400);
    assert.equal((await fetch(`${url}/api/chat`, { method: "POST", body: JSON.stringify({ message: " " }) })).status, 400);
    assert.equal((await fetch(`${url}/../package.json`)).status, 404);
  } finally {
    await close();
  }
});

test("a forged cookie is ignored", async () => {
  const protoDir = makePrototype();
  const { url, close } = await serve(protoDir, fakeTurn());
  try {
    const res = await fetch(`${url}/api/history`, { headers: { cookie: "skill_sid=../../etc" } });
    assert.deepEqual(await res.json(), { turns: [] });
  } finally {
    await close();
  }
});

test("the tools snapshot is written from tools/list and only refreshed on change", async () => {
  const { refreshToolsSnapshot } = await import("../tools-snapshot.mjs");
  const protoDir = makePrototype();
  let calls = 0;
  const connect = async () => { calls += 1; return [{ name: "get_order", description: "read", inputSchema: {}, annotations: {} }]; };
  const first = await refreshToolsSnapshot(protoDir, { connect });
  assert.equal(first.tools[0].name, "get_order");
  assert.equal(JSON.parse(readFileSync(join(protoDir, ".runtime-home", "tools.json"), "utf8")).server, "mock");
  assert.equal(await refreshToolsSnapshot(protoDir, { connect }), null);
  assert.equal(calls, 1);
  assert.ok(await refreshToolsSnapshot(protoDir, { connect, force: true }));
});

test("the page's modules are served as JavaScript", async () => {
  const protoDir = makePrototype();
  const { url, close } = await serve(protoDir, fakeTurn());
  try {
    for (const name of ["app.js", "markdown.mjs", "keys.mjs"]) {
      const res = await fetch(`${url}/${name}`);
      assert.equal(res.status, 200, name);
      assert.match(res.headers.get("content-type"), /text\/javascript/);
    }
  } finally {
    await close();
  }
});
