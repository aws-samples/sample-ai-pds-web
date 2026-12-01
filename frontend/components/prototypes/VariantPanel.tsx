"use client";
// frontend/components/prototypes/VariantPanel.tsx — build the same spec in other forms and compare
// (backend proto/variants.py, design §9).
//
// Under a base prototype's card: a button that adds a variant in another form (at most three per
// spec, the base included), and — once there is one — a table of what each variant did: build
// sessions and tokens, demo task outcomes, survey responses, preview activity. The table states
// counts; it never says which is better. The PM adopts one with a reason, which is what the
// handoff and Discovery then take.
import { useCallback, useEffect, useState } from "react";
import type { Dict } from "@/lib/i18n";
import { useT } from "@/lib/i18n/provider";
import { ApiError } from "@/lib/api/client";
import { errorMessage } from "@/lib/api/errorMessage";
import { FORMS, type SolutionFormKind } from "@/lib/api/solutionForm";
import { uploadFile } from "@/lib/api/client";
import Link from "next/link";
import {
  adoptVariant, createVariant, deleteVariant, getComparisonDoc, getVariants,
  type VariantComparison,
} from "@/lib/api/variants";
import { FORM_LABEL } from "./SolutionFormCard";

const btn = "px-2.5 py-1 rounded-lg border border-slate-300 text-xs disabled:opacity-50";

export function VariantPanel({ projectId, slug, readOnly = false, onChanged, version = 0 }: {
  projectId: string;
  /** The base prototype. */
  slug: string;
  readOnly?: boolean;
  /** After a variant is added or removed — the card list must be read again. */
  onChanged?: () => void;
  /** Bumped by the page when the list changes, to read the table again. */
  version?: number;
}) {
  const t = useT();
  const [data, setData] = useState<VariantComparison | null>(null);
  const [adding, setAdding] = useState(false);
  const [form, setForm] = useState<SolutionFormKind | null>(null);
  const [memo, setMemo] = useState("");
  const [adoptId, setAdoptId] = useState<string | null>(null);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // The Discovery request draft, once the comparison summary is uploaded (design §9).
  const [draftHref, setDraftHref] = useState<string | null>(null);

  async function prepareReflect() {
    setBusy(true); setError(null); setDraftHref(null);
    try {
      const doc = await getComparisonDoc(projectId, slug);
      if (!doc) throw new Error("no comparison");
      const up = await uploadFile(projectId, new File([doc.markdown], doc.name, { type: "text/markdown" }));
      const lines = [
        t("variant.draftIntro").replace("{adopted}", doc.adopted ?? slug),
        t(doc.base_is_adopted ? "variant.draftBaseAdopted" : "variant.draftBaseNotAdopted"),
        t("variant.draftRule"),
        t("variant.mention").replace("{path}", up.path),
      ];
      setDraftHref(`/projects/${projectId}/workspace?draft=${encodeURIComponent(lines.join("\n"))}`);
    } catch {
      setError(t("variant.reflectFailed"));
    } finally {
      setBusy(false);
    }
  }

  const reload = useCallback(async () => {
    try {
      setData(await getVariants(projectId, slug));
    } catch {
      setData(null);
    }
  }, [projectId, slug]);
  useEffect(() => { void reload(); }, [reload, version]);

  async function run(fn: () => Promise<unknown>, changed = false) {
    setBusy(true); setError(null);
    try {
      await fn();
      await reload();
      if (changed) onChanged?.();
      return true;
    } catch (err) {
      setError(err instanceof ApiError ? errorMessage(t, err.detail) : t("err.generic"));
      return false;
    } finally {
      setBusy(false);
    }
  }

  if (!data) return null;
  const used = new Set(data.rows.length ? data.rows.map((r) => r.form) : [data.base_form]);
  const full = data.rows.length >= data.max;
  const compared = data.rows.length > 1;

  return (
    <section className="mt-2 ml-2 text-xs" aria-label={t("variant.title")}>
      {!readOnly && !full && !adding && (
        <button type="button" className={btn} disabled={busy} onClick={() => setAdding(true)}>
          {t("variant.add")}
        </button>
      )}
      {adding && (
        <div className="mt-2 rounded-lg border border-slate-200 p-2 space-y-1">
          <p className="text-slate-600">{t("variant.addHint")}</p>
          <div className="flex flex-wrap gap-3">
            {FORMS.map((f) => (
              <label key={f} className="flex items-center gap-1">
                <input type="radio" name={`variant-${slug}`} disabled={used.has(f)}
                       checked={form === f} onChange={() => setForm(f)} />
                {t(FORM_LABEL[f])}
              </label>
            ))}
          </div>
          <input className="w-full rounded border border-slate-300 p-1" maxLength={300}
                 aria-label={t("variant.memo")} placeholder={t("variant.memo")} value={memo}
                 onChange={(e) => setMemo(e.target.value)} />
          <div className="flex gap-2 justify-end">
            <button type="button" className={btn} onClick={() => setAdding(false)}>
              {t("form.cancel")}
            </button>
            <button type="button" disabled={busy || !form || !memo.trim()}
                    className="px-2.5 py-1 rounded-lg bg-violet-600 text-white font-bold disabled:opacity-50"
                    onClick={() => void run(() => createVariant(projectId, slug, {
                      form: form as SolutionFormKind, scope: null, record_system: null,
                      record_name: "", target_tools: [], memo,
                    }), true).then((ok) => { if (ok) { setAdding(false); setForm(null); setMemo(""); } })}>
              {t("variant.create")}
            </button>
          </div>
        </div>
      )}

      {compared && (
        <div className="mt-2 overflow-x-auto">
          <h3 className="font-bold">{t("variant.title")}</h3>
          <p className="text-slate-500">{t("variant.hint")}</p>
          <table className="mt-1 w-full border-collapse" data-testid="variant-table">
            <thead>
              <tr className="text-left text-slate-500">
                {(["variant.colVariant", "variant.colForm", "variant.colBuilds", "variant.colTokens",
                   "variant.colDemo", "variant.colSurvey", "variant.colPreview", ""] as (keyof Dict | "")[])
                  .map((k, i) => <th key={i} className="p-1 font-medium">{k ? t(k) : ""}</th>)}
              </tr>
            </thead>
            <tbody>
              {data.rows.map((r) => (
                <tr key={r.id} className={`border-t border-slate-100 ${data.adopted === r.id ? "bg-emerald-50" : ""}`}>
                  <td className="p-1 font-mono">
                    {r.id}
                    {data.adopted === r.id && <span className="ml-1 text-emerald-700">{t("variant.adoptedMark")}</span>}
                  </td>
                  <td className="p-1">{t(FORM_LABEL[r.form])}</td>
                  <td className="p-1">{r.build_sessions}</td>
                  <td className="p-1">{(r.tokens.input + r.tokens.output).toLocaleString()}</td>
                  <td className="p-1">{r.demo.done}/{r.demo.stuck}/{r.demo.skipped}
                    <span className="text-slate-400"> ({t("variant.demoSessions").replace("{n}", String(r.demo.sessions))})</span>
                  </td>
                  <td className="p-1">{r.survey_responses}</td>
                  <td className="p-1">{r.preview.conversations} · {r.preview.turns}({r.preview.skill_turns}) · {r.preview.record_writes}</td>
                  <td className="p-1 whitespace-nowrap">
                    {!readOnly && data.adopted !== r.id && (
                      <button type="button" className={btn} disabled={busy}
                              onClick={() => { setAdoptId(r.id); setReason(""); }}>
                        {t("variant.adopt")}
                      </button>
                    )}
                    {!readOnly && r.id !== data.base && (
                      <button type="button" className={`${btn} ml-1 text-rose-600`} disabled={busy}
                              aria-label={`${r.id} ${t("variant.delete")}`}
                              onClick={() => {
                                if (window.confirm(t("variant.deleteConfirm").replace("{id}", r.id))) {
                                  void run(() => deleteVariant(projectId, r.id), true);
                                }
                              }}>
                        {t("variant.delete")}
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="text-slate-400 mt-1">{t("variant.legend")}</p>
          {data.adopted && (
            <p className="mt-1 text-emerald-800">
              {t("variant.adoptedLine").replace("{id}", data.adopted).replace("{reason}", data.adopted_reason)}
            </p>
          )}
          {data.adopted && !readOnly && (
            <div className="mt-2 flex gap-2 items-center">
              <button type="button" className={btn} disabled={busy} onClick={() => void prepareReflect()}>
                {t("variant.reflect")}
              </button>
              {draftHref && (
                <Link href={draftHref}
                      className="px-2.5 py-1 rounded-lg bg-violet-600 text-white font-bold">
                  {t("variant.openDraft")}
                </Link>
              )}
            </div>
          )}
          {adoptId && (
            <div className="mt-2 flex gap-2 items-center">
              <input className="flex-1 rounded border border-slate-300 p-1" maxLength={300}
                     aria-label={t("variant.reason")} placeholder={t("variant.reason")}
                     value={reason} onChange={(e) => setReason(e.target.value)} />
              <button type="button" className={btn} onClick={() => setAdoptId(null)}>{t("form.cancel")}</button>
              <button type="button" disabled={busy || !reason.trim()}
                      className="px-2.5 py-1 rounded-lg bg-emerald-600 text-white font-bold disabled:opacity-50"
                      onClick={() => void run(() => adoptVariant(projectId, slug, adoptId, reason))
                        .then((ok) => { if (ok) setAdoptId(null); })}>
                {t("variant.adoptConfirm").replace("{id}", adoptId)}
              </button>
            </div>
          )}
        </div>
      )}
      {error && <p role="alert" className="text-rose-600 mt-1">{error}</p>}
    </section>
  );
}
