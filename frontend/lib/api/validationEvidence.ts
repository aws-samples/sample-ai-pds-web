// What validation feedback exists for one prototype (backend proto/validation_evidence.py):
// the survey aggregate and the demo notes, the two files Step 6 synthesizes from.
import { apiFetch } from "./http";

export interface SurveyEvidence {
  path: string;
  /** Responses counted when the aggregate was last written; null if unreadable. */
  responses: number | null;
  /** The survey still takes answers, so the aggregate may grow after it is reflected. */
  open: boolean;
}

export interface DemoEvidence { path: string; sessions: number; participants: number }

export interface ValidationEvidence {
  survey: SurveyEvidence | null;
  /** A survey exists but "Synthesize results" has not been run yet. */
  survey_pending: boolean;
  demo: DemoEvidence | null;
  /** The agent's Step 6 synthesis, if it has written one. */
  results: string | null;
}

export async function getValidationEvidence(pid: string, slug: string): Promise<ValidationEvidence> {
  return (await apiFetch(
    `/projects/${encodeURIComponent(pid)}/prototypes/${encodeURIComponent(slug)}/validation-evidence`))!;
}
