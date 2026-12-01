// The page's pure parts: Markdown rendering, composer keys, thinking steps.
import { test } from "node:test";
import assert from "node:assert/strict";
import { inline, parse } from "../public/markdown.mjs";
import { shouldSend } from "../public/keys.mjs";
import { TurnTracker } from "../log.mjs";
import { buildOptions } from "../options.mjs";
import { makePrototype } from "./helpers.mjs";

const text = (nodes) => nodes.map((n) => (typeof n === "string" ? n : text(n.children))).join("");

test("headings, emphasis, inline code and line breaks", () => {
  const out = parse("## 판정: **담당자 확인**\n기준표 `C2` 행\n둘째 줄\n\n*참고*");
  assert.equal(out[0].tag, "h2");
  assert.equal(out[0].children[1].tag, "strong");
  assert.equal(out[1].tag, "p");
  assert.deepEqual(out[1].children.map((c) => c.tag ?? "text"), ["text", "code", "text", "br", "text"]);
  assert.equal(out[2].children[0].tag, "em");
});

test("tables keep their columns", () => {
  const [table] = parse("| 주문 | 판정 |\n|---|:---:|\n| SM-1001 | **가능** |\n| SM-1002 | 담당자 확인 |");
  assert.equal(table.tag, "table");
  const [thead, tbody] = table.children;
  assert.deepEqual(thead.children[0].children.map((th) => text(th.children)), ["주문", "판정"]);
  assert.equal(tbody.children.length, 2);
  assert.equal(tbody.children[0].children[1].children[0].tag, "strong");
});

test("lists nest by indentation and ordered lists keep their start", () => {
  const [ul] = parse("- 하나\n  - 하나의 하위\n- 둘");
  assert.equal(ul.tag, "ul");
  assert.equal(ul.children.length, 2);
  assert.equal(ul.children[0].children.at(-1).tag, "ul");
  const [ol] = parse("3. 셋\n4. 넷");
  assert.equal(ol.tag, "ol");
  assert.deepEqual(ol.attrs, { start: "3" });
});

test("code fences, quotes and rules", () => {
  const out = parse("```json\n{\"a\": 1}\n```\n> 인용\n\n---");
  assert.equal(out[0].tag, "pre");
  assert.equal(out[0].children[0].children[0], "{\"a\": 1}");
  assert.equal(out[1].tag, "blockquote");
  assert.equal(out[2].tag, "hr");
});

test("nothing becomes markup that the text did not ask for", () => {
  const [p] = parse("<script>alert(1)</script> <img src=x onerror=alert(1)>");
  assert.deepEqual(p.children, ["<script>alert(1)</script> <img src=x onerror=alert(1)>"]);
  const unsafe = inline("[x](javascript:alert(1))");
  assert.ok(unsafe.every((n) => typeof n === "string"), "a javascript: link stays text");
  const [link] = inline("[문서](https://example.com/a)");
  assert.equal(link.tag, "a");
  assert.equal(link.attrs.rel, "noopener noreferrer");
});

test("Enter sends, Shift+Enter and IME confirmation do not", () => {
  assert.equal(shouldSend({ key: "Enter" }), true);
  assert.equal(shouldSend({ key: "Enter", shiftKey: true }), false);
  assert.equal(shouldSend({ key: "Enter", isComposing: true }), false);
  assert.equal(shouldSend({ key: "Enter", keyCode: 229 }), false);
  assert.equal(shouldSend({ key: "a" }), false);
});

test("thinking summaries are execution steps, in order, outside the summary counts", () => {
  const tracker = new TurnTracker({ "return-check": [] });
  const evs = tracker.observe({ type: "assistant", message: { content: [
    { type: "thinking", thinking: "The return-check skill fits; invoke it first." },
    { type: "tool_use", id: "s", name: "Skill", input: { skill: "return-check" } },
    { type: "thinking", thinking: "" }] } });
  assert.deepEqual(evs.map((e) => e.kind), ["thinking", "skill"]);
  assert.equal(evs[0].text, "The return-check skill fits; invoke it first.");
  assert.deepEqual(tracker.summary(), { skills: ["return-check"], toolCalls: 0, recordWrites: 0,
    denied: [], ok: false });
});

test("the runner asks for thinking summaries", () => {
  const { options } = buildOptions({ protoDir: makePrototype(), parentEnv: { PATH: "/bin" } });
  assert.deepEqual(options.thinking, { type: "adaptive", display: "summarized" });
});

test("the tab keeps one session id per prototype path until it is reset", async () => {
  const { currentSession, resetSession, sessionLabel, storageKey } = await import("../public/session.mjs");
  const store = new Map();
  const storage = { getItem: (k) => store.get(k) ?? null, setItem: (k, v) => store.set(k, v) };
  const ids = ["1", "2", "3", "4"].map((c) => c.repeat(32));
  let n = 0;
  const make = () => ids[n++];
  const first = currentSession(storage, "/api/proto/p/s/", make);
  assert.equal(currentSession(storage, "/api/proto/p/s/", make), first);        // a reload continues
  assert.notEqual(currentSession(storage, "/api/proto/p/other/", make), first);  // another prototype
  const fresh = resetSession(storage, "/api/proto/p/s/", make);
  assert.notEqual(fresh, first);
  assert.equal(currentSession(storage, "/api/proto/p/s/", make), fresh);
  assert.equal(storageKey("/api/proto/p/s/"), "/api/proto/p/s/:skill-session");
  assert.equal(sessionLabel("abcdef"), "#abcd");
  const broken = { getItem: () => { throw new Error("off"); }, setItem: () => { throw new Error("off"); } };
  assert.match(currentSession(broken, "/x/"), /^[a-f0-9]{32}$/);
});
