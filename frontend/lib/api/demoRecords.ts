// Demo records: in-person demo sessions recorded in the Prototypes tab
// (backend proto/demo_notes.py). Every change rewrites demo-notes.md next to
// the spec, which Discovery's Step 6 reads as interview/demo feedback.
import { apiFetch } from "./http";

export type DemoOutcome = "done" | "stuck" | "skipped";

export interface DemoParticipant { role: string; count: number }
export interface DemoTask {
  task: string;
  outcome: DemoOutcome;
  note: string;
  /** The pain point or hypothesis a suggested task checks; "" or absent for hand-written ones. */
  validates?: string;
  /** Skill forms: the skill this task should invoke, "" for "none should be", null/absent when
   *  not checked (backend demo_notes.TaskResult). */
  expected_skill?: string | null;
  /** Skills the linked preview conversation invoked; absent when none was linked. */
  invoked_skills?: string[] | null;
  /** Judged by the person who watched — never derived from the two fields above. */
  skill_call?: SkillCall | null;
}

export type SkillCall = "right" | "wrong";

/** What a skill-form preview did during the demo (backend demo_notes.PreviewSummary). */
export interface PreviewSummary {
  conversations: number;
  turns: number;
  skills: string[];
  tool_calls: number;
  record_writes: number;
}

export interface DemoRecordInput {
  participants: DemoParticipant[];
  tasks: DemoTask[];
  notes: string;
  /** Only skill-form prototypes; absent keeps the record as before. */
  preview?: PreviewSummary | null;
}

/** One preview conversation (backend skill_runtime.conversations_view). */
export interface PreviewConversation extends PreviewSummary {
  id: string;
  first_at: string | null;
  last_at: string | null;
  first_request: string;
}

export async function getPreviewActivity(pid: string, slug: string): Promise<{
  conversations: PreviewConversation[];
}> {
  return (await apiFetch(
    `/projects/${encodeURIComponent(pid)}/prototypes/${encodeURIComponent(slug)}/preview-activity`))!;
}

/** Totals over the picked conversations. */
export function sumPreview(rows: PreviewConversation[]): PreviewSummary {
  const skills: string[] = [];
  for (const r of rows) for (const s of r.skills) if (!skills.includes(s)) skills.push(s);
  return {
    conversations: rows.length,
    turns: rows.reduce((n, r) => n + r.turns, 0),
    skills: skills.slice(0, 20),
    tool_calls: rows.reduce((n, r) => n + r.tool_calls, 0),
    record_writes: rows.reduce((n, r) => n + r.record_writes, 0),
  };
}

export interface DemoRecord extends DemoRecordInput {
  id: string;
  at: string;
  gen: number | null;
}

function base(pid: string, slug: string): string {
  return `/projects/${encodeURIComponent(pid)}/prototypes/${encodeURIComponent(slug)}/demo-records`;
}

export async function listDemoRecords(pid: string, slug: string): Promise<{
  records: DemoRecord[]; path: string | null;
}> {
  return (await apiFetch(base(pid, slug)))!;
}

export async function addDemoRecord(pid: string, slug: string, body: DemoRecordInput): Promise<{
  record: DemoRecord; path: string;
}> {
  return (await apiFetch(base(pid, slug), { method: "POST", body: JSON.stringify(body) }))!;
}

export async function deleteDemoRecord(pid: string, slug: string, id: string): Promise<void> {
  await apiFetch(`${base(pid, slug)}/${encodeURIComponent(id)}`, { method: "DELETE" });
}

// Suggested tasks (backend proto/demo_tasks.py): derived from the spec, spec-as-built, change
// history and pain points, cached per version of those documents. `stale` means the documents
// changed since this list was made — the panel offers a new one but keeps showing this one.
export interface SuggestedTask {
  task: string;
  validates: string;
  /** Skill forms: a candidate expectation, like the task itself (see DemoTask.expected_skill). */
  expected_skill?: string | null;
}

/** A skill the preview can invoke (backend skill_runtime.skill_catalog). */
export interface SkillInfo { name: string; description: string }

export interface DemoTaskSuggestion {
  key: string;
  at: string;
  gen: number | null;
  hypothesis: string;
  tasks: SuggestedTask[];
}

export interface DemoTasksView {
  suggestion: DemoTaskSuggestion | null;
  stale: boolean;
  /** A build session is mid-work; the backend refuses to suggest until it finishes. */
  building: boolean;
  /** Skill forms only: the skills an expected skill can name. Empty (or absent) otherwise. */
  skills?: SkillInfo[];
}

function tasksPath(pid: string, slug: string): string {
  return `/projects/${encodeURIComponent(pid)}/prototypes/${encodeURIComponent(slug)}/demo-tasks`;
}

export async function getDemoTasks(pid: string, slug: string): Promise<DemoTasksView> {
  return (await apiFetch(tasksPath(pid, slug)))!;
}

export async function suggestDemoTasks(pid: string, slug: string,
                                       refresh = false): Promise<DemoTasksView> {
  return (await apiFetch(tasksPath(pid, slug),
    { method: "POST", body: JSON.stringify({ refresh }) }))!;
}
