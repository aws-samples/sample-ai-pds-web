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
}

export interface DemoRecordInput {
  participants: DemoParticipant[];
  tasks: DemoTask[];
  notes: string;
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
export interface SuggestedTask { task: string; validates: string }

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
