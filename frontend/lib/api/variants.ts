// Variants: one spec built in up to three forms and compared (backend proto/variants.py). The
// table shows counts and records only; the PM adopts one with a reason.
import { apiFetch } from "./http";
import type { FormDecisionInput, SolutionFormKind } from "./solutionForm";

export interface VariantRow {
  id: string;
  form: SolutionFormKind;
  memo: string;
  build_sessions: number;
  tokens: { requests: number; input: number; output: number; cache_read: number; cache_write: number };
  demo: { sessions: number; participants: number; done: number; stuck: number; skipped: number };
  survey_responses: number;
  preview: { conversations: number; turns: number; skill_turns: number; record_writes: number };
}

export interface VariantComparison {
  base: string;
  max: number;
  /** Empty until there is a variant; then the base and its variants. */
  rows: VariantRow[];
  base_form: SolutionFormKind;
  adopted: string | null;
  adopted_reason: string;
  adopted_at: string | null;
}

export interface ComparisonDoc {
  markdown: string;
  name: string;
  adopted: string | null;
  base_is_adopted: boolean;
}

function base(pid: string, slug: string): string {
  return `/projects/${encodeURIComponent(pid)}/prototypes/${encodeURIComponent(slug)}`;
}

export async function getVariants(pid: string, slug: string): Promise<VariantComparison> {
  return (await apiFetch<VariantComparison>(`${base(pid, slug)}/variants`))!;
}

export async function createVariant(pid: string, slug: string,
                                    body: FormDecisionInput): Promise<VariantComparison & { id: string }> {
  return (await apiFetch(`${base(pid, slug)}/variants`, {
    method: "POST", body: JSON.stringify(body) }))!;
}

export async function adoptVariant(pid: string, slug: string, variant: string,
                                   reason: string): Promise<VariantComparison> {
  return (await apiFetch<VariantComparison>(`${base(pid, slug)}/variants/adopt`, {
    method: "PUT", body: JSON.stringify({ variant, reason }) }))!;
}

export async function deleteVariant(pid: string, variant: string): Promise<void> {
  await apiFetch(`${base(pid, variant)}/variant`, { method: "DELETE" });
}

export async function getComparisonDoc(pid: string, slug: string): Promise<ComparisonDoc | null> {
  try {
    return await apiFetch<ComparisonDoc>(`${base(pid, slug)}/variants/comparison`);
  } catch {
    return null;   // 404: no variants
  }
}
