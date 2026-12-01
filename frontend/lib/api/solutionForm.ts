// A prototype's deliverable form (backend proto/solution_form.py). The PM decides it before the
// first build; a suggestion can be asked for, but nothing is preselected and a reason is required.
// No decision means "app" — today's build.
import { apiFetch } from "./http";
import type { AiTool } from "./workContext";

export const FORMS = ["app", "ai-tool", "ai-tool-with-system", "pipeline"] as const;
export type SolutionFormKind = (typeof FORMS)[number];
export type Scope = "task" | "workflow";
export type RecordSystem = "exists" | "none" | "not-needed";

export interface FormDecisionInput {
  form: SolutionFormKind;
  scope: Scope | null;
  record_system: RecordSystem | null;
  record_name: string;
  target_tools: AiTool[];
  memo: string;
  /** `ai-tool` only: validated with no tool connection — every input comes from the user. */
  no_tools?: boolean;
}

export interface FormDecision extends FormDecisionInput { decided_at: string }

export interface FormEvidence { quote: string; source: string }
export interface FormAxis { value: string; evidence: FormEvidence[] }
export interface FormCandidate { form: SolutionFormKind; why: string; loses: string }

export interface FormSuggestion {
  key: string;
  at: string;
  scope: FormAxis;
  record_system: FormAxis;
  candidates: FormCandidate[];
  no_target_tool: boolean;
}

export interface SolutionFormView {
  decision: FormDecision | null;
  suggestion: FormSuggestion | null;
  stale: boolean;
  /** Build history exists: the form changes only through a reset. */
  locked: boolean;
  building: boolean;
}

function base(pid: string, slug: string): string {
  return `/projects/${encodeURIComponent(pid)}/prototypes/${encodeURIComponent(slug)}/solution-form`;
}

export async function getSolutionForm(pid: string, slug: string): Promise<SolutionFormView> {
  return (await apiFetch<SolutionFormView>(base(pid, slug)))!;
}

export async function suggestSolutionForm(pid: string, slug: string,
                                          refresh = false): Promise<SolutionFormView> {
  return (await apiFetch<SolutionFormView>(`${base(pid, slug)}/suggest`, {
    method: "POST", body: JSON.stringify({ refresh }),
  }))!;
}

export async function saveSolutionForm(pid: string, slug: string,
                                       body: FormDecisionInput): Promise<SolutionFormView> {
  return (await apiFetch<SolutionFormView>(base(pid, slug), {
    method: "PUT", body: JSON.stringify(body),
  }))!;
}

/** Forms built as skill + mock MCP instead of an app. */
export function isSkillForm(form: SolutionFormKind | null | undefined): boolean {
  return form === "ai-tool" || form === "ai-tool-with-system";
}
