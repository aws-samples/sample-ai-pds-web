import { test } from "node:test";
import assert from "node:assert/strict";
import { createServer } from "node:http";
import { readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import * as attach from "../attachments.mjs";
import { ACCEPT, classify, dataConsentKey, docxUrl } from "../public/attach.mjs";
import { createApp } from "../server.mjs";
import { makePrototype } from "./helpers.mjs";

const SID = "d".repeat(32);
const IMG = "iVBORw0KGgo=";

test("files become the blocks Claude takes as they are", () => {
  const list = attach.check([
    { name: "메모.md", kind: "text", text: "# 메모\nSM-1003", size: 20 },
    { name: "요청서.pdf", kind: "pdf", data: "JVBERi0=", size: 5 },
    { name: "화면.png", kind: "image", media_type: "image/png", data: IMG, size: 8 }]);
  const blocks = attach.contentBlocks("이거 봐 줘", list);
  assert.deepEqual(blocks[0], { type: "text", text: "이거 봐 줘" });
  assert.deepEqual(blocks[1], { type: "document", title: "메모.md",
    source: { type: "text", media_type: "text/plain", data: "# 메모\nSM-1003" } });
  assert.deepEqual(blocks[2], { type: "document", title: "요청서.pdf",
    source: { type: "base64", media_type: "application/pdf", data: "JVBERi0=" } });
  assert.deepEqual(blocks[3], { type: "image", source: { type: "base64", media_type: "image/png", data: IMG } });
  assert.deepEqual(attach.metadata(list).map((m) => m.kind), ["text", "pdf", "image"]);
});

test("malformed or too many attachments are refused", () => {
  for (const bad of [
    [{ kind: "text", text: 1 }], [{ kind: "image", media_type: "image/svg+xml", data: IMG }],
    [{ kind: "image", media_type: "image/png", data: "<script>" }], [{ kind: "pdf", data: "a b" }],
    [{ kind: "docx", data: IMG }], [1, 2, 3, 4].map(() => ({ kind: "text", text: "x" })), "nope",
    [{ kind: "text", text: "x".repeat(attach.MAX_TEXT_CHARS + 1) }],
  ]) assert.throws(() => attach.check(bad));
  assert.deepEqual(attach.check(undefined), []);
});

test("the page follows what the Claude apps take", () => {
  assert.deepEqual(classify("화면.PNG", 10), { kind: "image", media_type: "image/png" });
  assert.equal(classify("요청서.pdf", 10).kind, "pdf");
  assert.equal(classify("요청서.docx", 10).kind, "docx");            // as extracted text
  for (const n of ["a.md", "a.csv", "a.json", "a.vtt", "a.html"]) assert.equal(classify(n, 10).kind, "text", n);
  for (const n of ["a.xlsx", "a.xls"]) assert.equal(classify(n, 10).error, "sheet", n);
  for (const n of ["a.pptx", "a.hwpx", "a.hwp"]) assert.equal(classify(n, 10).error, "unsupported", n);
  assert.equal(classify("a.doc", 10).error, "legacy");
  assert.equal(classify("a.exe", 10).error, "type");
  assert.deepEqual(classify("big.png", 4_000_000), { error: "size", kind: "image" });
  assert.equal(classify("big.pdf", 5_000_000).error, "size");
  assert.ok(ACCEPT.includes(".docx") && !ACCEPT.includes(".xlsx") && ACCEPT.includes(".csv"));
  assert.equal(docxUrl("/api/proto/p/s/"), "/api/proto/p/s/__aipds/docx-text");
  assert.equal(dataConsentKey("/api/proto/p/s/"), "/api/proto/p/s/:attach-consent");
});

async function serve(protoDir, runTurn) {
  const server = createServer(createApp({ protoDir, base: "/b", runTurn }));
  await new Promise((r) => server.listen(0, "127.0.0.1", r));
  return { url: `http://127.0.0.1:${server.address().port}/b`, close: () => new Promise((r) => server.close(r)) };
}

const turn = (seen) => async ({ prompt }) => {
  seen.push(prompt);
  return { references: {}, messages: (async function* () {
    yield { type: "assistant", message: { content: [{ type: "text", text: "확인했습니다" }] } };
    yield { type: "result", subtype: "success" };
  })() };
};

const post = (url, body) => fetch(`${url}/api/chat`, { method: "POST",
  headers: { "content-type": "application/json", "x-skill-session": SID }, body: JSON.stringify(body) });

test("a turn with attachments reaches the model as blocks and the log keeps names only", async () => {
  const protoDir = makePrototype();
  const seen = [];
  const { url, close } = await serve(protoDir, turn(seen));
  try {
    const res = await post(url, { message: "", attachments: [
      { name: "주문.csv", kind: "text", text: "id,item\nSM-1001,충전기", size: 30 }] });
    assert.equal(res.status, 200);
    await res.text();
    assert.ok(Array.isArray(seen[0]));
    assert.equal(seen[0][0].text, "(첨부한 파일을 봐 줘.)");
    assert.equal(seen[0][1].type, "document");
    assert.match(seen[0][1].source.data, /SM-1001,충전기/);
    const log = readFileSync(join(protoDir, ".runtime-home", "conversations", `${SID}.jsonl`), "utf8");
    assert.match(log, /"attachments":\[\{"name":"주문.csv","kind":"text","size":30\}\]/);
    assert.doesNotMatch(log, /충전기/);
    // Plain turns stay a plain string prompt.
    await (await post(url, { message: "안녕" })).text();
    assert.equal(seen[1], "안녕");
  } finally {
    await close();
  }
});

test("a prototype can turn attachments off", async () => {
  const protoDir = makePrototype();
  const config = JSON.parse(readFileSync(join(protoDir, "prototype.json"), "utf8"));
  writeFileSync(join(protoDir, "prototype.json"), JSON.stringify({ ...config, attachments: false }));
  const { url, close } = await serve(protoDir, turn([]));
  try {
    assert.equal((await (await fetch(`${url}/api/config`)).json()).attachments, false);
    const res = await post(url, { message: "x", attachments: [{ name: "a.md", kind: "text", text: "a" }] });
    assert.equal(res.status, 400);
  } finally {
    await close();
  }
});
