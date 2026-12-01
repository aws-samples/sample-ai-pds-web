// Work context (backend aipds/work_context.py): where the work's history lives today and
// which AI tools the target users have. Optional PM input that feeds the solution-form
// decision; handed to Discovery only when the PM uploads it as material.
import { apiFetch } from "./http";

export const AI_TOOLS = ["claude", "chatgpt", "kiro", "amazon-quick", "none", "unknown"] as const;
export type AiTool = (typeof AI_TOOLS)[number];

export interface WorkContext {
  record_location: string;
  ai_tools: AiTool[];
  ai_tools_note: string;
  updated_at?: string | null;
}

export interface WorkContextView {
  context: WorkContext | null;
  /** The Markdown to upload, in the project language; null when nothing is filled in. */
  markdown: string | null;
  upload_name: string;
}

function path(pid: string): string {
  return `/projects/${encodeURIComponent(pid)}/work-context`;
}

export async function getWorkContext(pid: string): Promise<WorkContextView> {
  return (await apiFetch<WorkContextView>(path(pid)))!;
}

export async function saveWorkContext(pid: string, body: WorkContext): Promise<WorkContextView> {
  return (await apiFetch<WorkContextView>(path(pid), {
    method: "PUT", body: JSON.stringify(body),
  }))!;
}
