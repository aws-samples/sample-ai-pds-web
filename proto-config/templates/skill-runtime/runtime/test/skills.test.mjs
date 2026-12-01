import { test } from "node:test";
import assert from "node:assert/strict";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { prepareHome, skillNames } from "../skills.mjs";
import { makePrototype } from "./helpers.mjs";

test("references are appended to the copied skill, frontmatter untouched", () => {
  const protoDir = makePrototype();
  const { work, names, references } = prepareHome(protoDir);
  assert.deepEqual(names, ["return-check"]);
  const body = readFileSync(join(work, ".claude", "skills", "return-check", "SKILL.md"), "utf8");
  assert.ok(body.startsWith("---\nname: return-check\n"));
  assert.match(body, /## Reference file: references\/criteria\.md/);
  assert.match(body, /\| C1 \|/);
  assert.deepEqual(references["return-check"], ["references/criteria.md"]);
  // The source skill is not modified.
  assert.doesNotMatch(readFileSync(join(protoDir, "skills", "return-check", "SKILL.md"), "utf8"),
    /Reference file/);
});

test("odd folder names and folders without SKILL.md are not skills", () => {
  const protoDir = makePrototype();
  mkdirSync(join(protoDir, "skills", "Bad Name"), { recursive: true });
  writeFileSync(join(protoDir, "skills", "Bad Name", "SKILL.md"), "x");
  mkdirSync(join(protoDir, "skills", "empty"), { recursive: true });
  assert.deepEqual(skillNames(protoDir), ["return-check"]);
});

test("scripts are not carried as references", () => {
  const protoDir = makePrototype();
  writeFileSync(join(protoDir, "skills", "return-check", "calc.py"), "print(1)");
  const { references } = prepareHome(protoDir);
  assert.deepEqual(references["return-check"], ["references/criteria.md"]);
});

test("a removed skill disappears on the next turn", () => {
  const protoDir = makePrototype();
  const { work } = prepareHome(protoDir);
  writeFileSync(join(protoDir, "skills", "return-check", "SKILL.md.bak"), "x");
  const target = join(work, ".claude", "skills", "stale");
  mkdirSync(target, { recursive: true });
  prepareHome(protoDir);
  assert.equal(existsSync(target), false);
});

test("project settings are rewritten on every turn", () => {
  const protoDir = makePrototype();
  const { work } = prepareHome(protoDir);
  const path = join(work, ".claude", "settings.json");
  writeFileSync(path, JSON.stringify({ permissions: { allow: ["Bash"] } }));
  prepareHome(protoDir);
  assert.deepEqual(JSON.parse(readFileSync(path, "utf8")), { permissions: { defaultMode: "dontAsk" } });
});
