"use client";
// frontend/components/prototypes/SolutionFormCard.tsx — the PM's decision on a prototype's form
// (backend proto/solution_form.py).
//
// Before the first build it sits under the card, ahead of the build button; after it, it shrinks
// to one line in the card's info area. A suggestion is generated only when asked for, and its
// candidates are shown as candidates: nothing is preselected, and saving needs a one-line reason.
// The build is never blocked — no decision builds an app, as before.
import { useCallback, useEffect, useState } from "react";
import type { Dict } from "@/lib/i18n";
import { useT } from "@/lib/i18n/provider";
import { ApiError } from "@/lib/api/client";
import { errorMessage } from "@/lib/api/errorMessage";
import {
  FORMS, getSolutionForm, saveSolutionForm, suggestSolutionForm,
  type FormDecisionInput, type RecordSystem, type Scope, type SolutionFormKind,
  type SolutionFormView,
} from "@/lib/api/solutionForm";
import { AI_TOOLS, type AiTool } from "@/lib/api/workContext";

export const FORM_LABEL: Record<SolutionFormKind, keyof Dict> = {
  app: "form.app",
  "ai-tool": "form.aiTool",
  "ai-tool-with-system": "form.aiToolWithSystem",
  pipeline: "form.pipeline",
};
const FORM_HINT: Record<SolutionFormKind, keyof Dict> = {
  app: "form.appHint",
  "ai-tool": "form.aiToolHint",
  "ai-tool-with-system": "form.aiToolWithSystemHint",
  pipeline: "form.pipelineHint",
};
const SCOPE_LABEL: Record<Scope, keyof Dict> = { task: "form.scopeTask", workflow: "form.scopeWorkflow" };
const RECORD_LABEL: Record<RecordSystem, keyof Dict> = {
  exists: "form.recordExists", none: "form.recordNone", "not-needed": "form.recordNotNeeded",
};
const TOOL_KEY: Record<AiTool, keyof Dict> = {
  claude: "workContext.toolClaude", chatgpt: "workContext.toolChatgpt", kiro: "workContext.toolKiro",
  "amazon-quick": "workContext.toolQuick", none: "workContext.toolNone",
  unknown: "workContext.toolUnknown",
};

const EMPTY: Omit<FormDecisionInput, "form"> & { form: SolutionFormKind | null } = {
  form: null, scope: null, record_system: null, record_name: "", target_tools: [], memo: "",
  no_tools: false,
};

export function SolutionFormCard({ projectId, slug, built, readOnly = false }: {
  projectId: string;
  slug: string;
  /** The prototype has been built (or is building): show the one-line summary. */
  built: boolean;
  readOnly?: boolean;
}) {
  const t = useT();
  const [view, setView] = useState<SolutionFormView | null>(null);
  const [form, setForm] = useState(EMPTY);
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const adopt = useCallback((v: SolutionFormView) => {
    setView(v);
    if (v.decision) {
      const { decided_at: _ignored, ...rest } = v.decision;
      setForm(rest);
    }
  }, []);

  useEffect(() => {
    let alive = true;
    getSolutionForm(projectId, slug).then((v) => { if (alive) adopt(v); }).catch(() => {});
    return () => { alive = false; };
  }, [projectId, slug, adopt]);

  async function run(fn: () => Promise<SolutionFormView>, after?: () => void) {
    setBusy(true); setError(null);
    try {
      adopt(await fn());
      after?.();
    } catch (err) {
      setError(err instanceof ApiError ? errorMessage(t, err.detail) : t("err.generic"));
    } finally {
      setBusy(false);
    }
  }

  if (view === null) return null;
  const decision = view.decision;

  if (decision && !editing) {
    return (
      <p className="text-xs text-slate-600 mt-1" data-testid="form-summary">
        <span className="font-medium">{t("form.label")}:</span> {t(FORM_LABEL[decision.form])}
        {decision.no_tools && <> · {t("form.noToolsShort")}</>}
        {decision.record_name && <> · {decision.record_name}</>}
        <span className="text-slate-400"> · {decision.memo}</span>
        {decision.form === "pipeline" && <span className="block text-amber-700">{t("form.pipelineHint")}</span>}
        {!readOnly && (
          <button type="button" className="ml-2 underline text-violet-700 disabled:opacity-50"
                  disabled={busy || view.building} onClick={() => setEditing(true)}>
            {t("form.edit")}
          </button>
        )}
        {view.locked && <span className="block text-slate-400">{t("form.lockedHint")}</span>}
      </p>
    );
  }
  // Built without a decision: an app, as before. Offer the decision quietly, never in the way.
  if (!decision && built && !editing) {
    return readOnly ? null : (
      <p className="text-xs text-slate-500 mt-1">
        {t("form.label")}: {t("form.app")} ({t("form.notDecided")})
        <button type="button" className="ml-2 underline text-violet-700" onClick={() => setEditing(true)}>
          {t("form.record")}
        </button>
      </p>
    );
  }
  if (readOnly) return null;

  const suggestion = view.suggestion;
  const canSave = form.form !== null && form.memo.trim() !== "" && !busy && !view.building;
  const save = () => run(() => saveSolutionForm(projectId, slug, form as FormDecisionInput),
                         () => setEditing(false));

  return (
    <section className="mt-2 rounded-lg border border-violet-100 bg-violet-50/40 p-3 text-sm"
             aria-label={t("form.title")}>
      <div className="flex items-center justify-between gap-2">
        <h3 className="font-bold text-sm">{t("form.title")}</h3>
        <button type="button" disabled={busy || view.building}
                onClick={() => void run(() => suggestSolutionForm(projectId, slug, !!suggestion))}
                className="text-xs px-2.5 py-1 rounded-lg border border-violet-300 text-violet-700 disabled:opacity-50">
          {suggestion ? t("form.suggestAgain") : t("form.suggest")}
        </button>
      </div>
      <p className="text-xs text-slate-500 mt-1">{t("form.intro")}</p>

      {suggestion && (
        <div className="mt-2 rounded-lg bg-white border border-slate-200 p-2 text-xs space-y-1"
             data-testid="form-suggestion">
          {view.stale && <p className="text-amber-700">{t("form.stale")}</p>}
          <p>
            <span className="font-medium">{t("form.scope")}:</span>{" "}
            {t(SCOPE_LABEL[suggestion.scope.value as Scope] ?? "form.scopeTask")}
            {suggestion.scope.evidence.map((e, i) => (
              <span key={i} className="block text-slate-500">“{e.quote}” — {e.source}</span>
            ))}
          </p>
          <p>
            <span className="font-medium">{t("form.recordSystem")}:</span>{" "}
            {t(RECORD_LABEL[suggestion.record_system.value as RecordSystem] ?? "form.recordNone")}
            {suggestion.record_system.evidence.map((e, i) => (
              <span key={i} className="block text-slate-500">“{e.quote}” — {e.source}</span>
            ))}
          </p>
          <ul className="list-disc pl-4">
            {suggestion.candidates.map((c) => (
              <li key={c.form}>
                <span className="font-medium">{t(FORM_LABEL[c.form])}</span> — {c.why}
                {c.loses && <span className="block text-slate-500">{t("form.loses")}: {c.loses}</span>}
              </li>
            ))}
          </ul>
          {suggestion.no_target_tool && <p className="text-amber-700">{t("form.noTargetTool")}</p>}
          <p className="text-slate-400">{t("form.candidatesOnly")}</p>
        </div>
      )}

      <fieldset className="mt-2">
        <legend className="text-xs font-medium">{t("form.label")}</legend>
        {FORMS.map((f) => (
          <label key={f} className="flex items-start gap-2 text-xs mt-1">
            <input type="radio" name={`form-${slug}`} checked={form.form === f}
                   disabled={view.locked && decision !== null && decision.form !== f}
                   onChange={() => setForm((x) => ({
                     ...x, form: f, no_tools: f === "ai-tool" ? x.no_tools : false }))} />
            <span>
              <span className="font-medium">{t(FORM_LABEL[f])}</span>
              <span className="block text-slate-500">{t(FORM_HINT[f])}</span>
            </span>
          </label>
        ))}
        {form.form === "ai-tool" && (
          // The PM's call, never the build's: data access is the first thing real work runs into.
          <label className="flex items-start gap-2 text-xs mt-2 ml-5">
            <input type="checkbox" checked={!!form.no_tools}
                   disabled={view.locked && decision !== null}
                   onChange={() => setForm((x) => ({ ...x, no_tools: !x.no_tools }))} />
            <span>
              <span className="font-medium">{t("form.noTools")}</span>
              <span className="block text-slate-500">{t("form.noToolsHint")}</span>
            </span>
          </label>
        )}
      </fieldset>

      <div className="mt-2 grid gap-2 sm:grid-cols-2 text-xs">
        <label>
          {t("form.scope")}
          <select className="block mt-0.5 w-full rounded border border-slate-300 p-1"
                  value={form.scope ?? ""}
                  onChange={(e) => setForm((x) => ({ ...x, scope: (e.target.value || null) as Scope | null }))}>
            <option value="">-</option>
            <option value="task">{t("form.scopeTask")}</option>
            <option value="workflow">{t("form.scopeWorkflow")}</option>
          </select>
        </label>
        <label>
          {t("form.recordSystem")}
          <select className="block mt-0.5 w-full rounded border border-slate-300 p-1"
                  value={form.record_system ?? ""}
                  onChange={(e) => setForm((x) => ({
                    ...x, record_system: (e.target.value || null) as RecordSystem | null }))}>
            <option value="">-</option>
            <option value="exists">{t("form.recordExists")}</option>
            <option value="none">{t("form.recordNone")}</option>
            <option value="not-needed">{t("form.recordNotNeeded")}</option>
          </select>
        </label>
        <label className="sm:col-span-2">
          {t("form.recordName")}
          <input className="block mt-0.5 w-full rounded border border-slate-300 p-1" maxLength={120}
                 placeholder={t("form.recordNamePlaceholder")} value={form.record_name}
                 onChange={(e) => setForm((x) => ({ ...x, record_name: e.target.value }))} />
        </label>
      </div>
      <fieldset className="mt-2 text-xs">
        <legend>{t("form.targetTools")}</legend>
        <div className="flex flex-wrap gap-2 mt-0.5">
          {AI_TOOLS.map((tool) => (
            <label key={tool} className="flex items-center gap-1">
              <input type="checkbox" checked={form.target_tools.includes(tool)}
                     onChange={() => setForm((x) => ({
                       ...x,
                       target_tools: x.target_tools.includes(tool)
                         ? x.target_tools.filter((y) => y !== tool) : [...x.target_tools, tool],
                     }))} />
              {t(TOOL_KEY[tool])}
            </label>
          ))}
        </div>
      </fieldset>
      {form.target_tools.includes("none") && <p className="text-xs text-amber-700 mt-1">{t("form.noTargetTool")}</p>}
      <label className="block mt-2 text-xs">
        {t("form.memo")}
        <input className="block mt-0.5 w-full rounded border border-slate-300 p-1" maxLength={300}
               value={form.memo} onChange={(e) => setForm((x) => ({ ...x, memo: e.target.value }))} />
      </label>
      {form.form === "pipeline" && <p className="text-xs text-amber-700 mt-1">{t("form.pipelineHint")}</p>}
      {view.locked && <p className="text-xs text-slate-500 mt-1">{t("form.lockedHint")}</p>}
      {error && <p role="alert" className="text-xs text-rose-600 mt-1">{error}</p>}
      <div className="mt-2 flex justify-end gap-2">
        {(decision || built) && (
          <button type="button" className="text-xs px-2.5 py-1 rounded-lg border border-slate-300"
                  onClick={() => setEditing(false)}>
            {t("form.cancel")}
          </button>
        )}
        <button type="button" disabled={!canSave} onClick={() => void save()}
                className="text-xs px-2.5 py-1 rounded-lg bg-violet-600 text-white font-bold disabled:opacity-50">
          {t("form.save")}
        </button>
      </div>
    </section>
  );
}
