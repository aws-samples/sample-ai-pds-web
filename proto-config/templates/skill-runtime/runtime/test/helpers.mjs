// Test helpers: a throwaway prototype tree built from the template's example.
import { cpSync, mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

export const TEMPLATE = dirname(dirname(dirname(fileURLToPath(import.meta.url))));

export function makePrototype() {
  const dir = join(mkdtempSync(join(tmpdir(), "skill-runtime-")), "prototype");
  cpSync(join(TEMPLATE, "example"), dir, { recursive: true });
  cpSync(join(TEMPLATE, "runtime"), join(dir, "runtime"), { recursive: true });
  return dir;
}
