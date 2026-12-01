// Prepares the runtime home (`.runtime-home/`) from the prototype's `skills/`.
//
// The preview runs without the Read tool, so a skill cannot open its reference files
// on demand the way it does in Claude Code. Instead each reference file is appended to
// the copied SKILL.md: invoking the skill hands the model the whole skill at once.
// The SKILL.md frontmatter (name, description) is untouched, so whether the skill is
// picked for a request is still decided by its description alone.
import { existsSync, mkdirSync, readdirSync, readFileSync, rmSync,
  statSync, writeFileSync } from "node:fs";
import { join, relative } from "node:path";

const MAX_REFERENCE_BYTES = 256 * 1024;

function listFiles(dir) {
  const out = [];
  for (const name of readdirSync(dir).sort()) {
    const full = join(dir, name);
    const st = statSync(full);
    if (st.isDirectory()) out.push(...listFiles(full));
    else if (st.isFile()) out.push(full);
  }
  return out;
}

/** Skill folder names under `skills/` that contain a SKILL.md. */
export function skillNames(protoDir) {
  const root = join(protoDir, "skills");
  if (!existsSync(root)) return [];
  return readdirSync(root).filter((name) =>
    /^[a-z0-9][a-z0-9-]*$/.test(name) && existsSync(join(root, name, "SKILL.md"))).sort();
}

/**
 * Copy skills into `<home>/.claude/skills/` with references inlined.
 * Returns { names, references: { [skill]: [relative paths] } }.
 */
export function prepareSkills(protoDir, home) {
  const target = join(home, ".claude", "skills");
  rmSync(target, { recursive: true, force: true });
  mkdirSync(target, { recursive: true });
  const references = {};
  const names = skillNames(protoDir);
  for (const name of names) {
    const src = join(protoDir, "skills", name);
    const dst = join(target, name);
    mkdirSync(dst, { recursive: true });
    let body = readFileSync(join(src, "SKILL.md"), "utf8");
    const refs = [];
    for (const file of listFiles(src)) {
      const rel = relative(src, file);
      if (rel === "SKILL.md" || !/\.(md|txt|csv|json|ya?ml)$/i.test(rel)) continue;
      if (statSync(file).size > MAX_REFERENCE_BYTES) continue;
      refs.push(rel);
      body += `\n\n---\n\n<!-- reference: ${rel} -->\n## Reference file: ${rel}\n\n`
        + readFileSync(file, "utf8");
    }
    writeFileSync(join(dst, "SKILL.md"), body);
    references[name] = refs;
  }
  return { names, references };
}

/**
 * Fresh runtime home. `home` is HOME and CLAUDE_CONFIG_DIR for the CLI; `work` (inside
 * it) is the session's cwd and holds the project settings and skills. They must differ:
 * measured with CLI 2.1.333, a cwd equal to HOME makes the CLI skip the project
 * `.claude/` (it is the user directory then), and no project skill is found.
 */
export function prepareHome(protoDir) {
  const home = join(protoDir, ".runtime-home");
  const work = join(home, "work");
  mkdirSync(join(work, ".claude"), { recursive: true });
  // Project settings: nothing beyond the defaults. Written every start so a stale
  // file from an older template cannot widen permissions.
  writeFileSync(join(work, ".claude", "settings.json"), JSON.stringify({
    permissions: { defaultMode: "dontAsk" },
  }, null, 2));
  return { home, work, ...prepareSkills(protoDir, work) };
}

