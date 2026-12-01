"use client";
// frontend/components/workspace/WorkContextModal.tsx
//
// Two optional questions the upstream interview does not ask but the solution-form decision
// needs (backend aipds/work_context.py). Saving keeps them in a web-owned key; nothing reaches
// the agent until the PM presses "put into Discovery as material", which uploads the Markdown
// through the ordinary upload route and leaves it as an attachment chip for the next message.
import { useEffect, useRef, useState } from "react";
import { useT } from "@/lib/i18n/provider";
import type { Dict } from "@/lib/i18n";
import {
  AI_TOOLS, getWorkContext, saveWorkContext, type AiTool, type WorkContext,
} from "@/lib/api/workContext";
import type { UploadProblem } from "@/lib/uploads";

const TOOL_KEY: Record<AiTool, keyof Dict> = {
  claude: "workContext.toolClaude",
  chatgpt: "workContext.toolChatgpt",
  kiro: "workContext.toolKiro",
  "amazon-quick": "workContext.toolQuick",
  none: "workContext.toolNone",
  unknown: "workContext.toolUnknown",
};

const EMPTY: WorkContext = { record_location: "", ai_tools: [], ai_tools_note: "" };

export function WorkContextModal({ projectId, onClose, onAttach, readOnly = false }: {
  projectId: string;
  onClose: () => void;
  /** Upload one file and put it in an attachment chip (the workspace's attach path). */
  onAttach: (file: File) => Promise<UploadProblem | null>;
  readOnly?: boolean;
}) {
  const t = useT();
  const dialogRef = useRef<HTMLDivElement>(null);
  const [form, setForm] = useState<WorkContext>(EMPTY);
  const [loaded, setLoaded] = useState(false);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => { dialogRef.current?.focus(); }, []);
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [onClose]);
  useEffect(() => {
    let alive = true;
    getWorkContext(projectId)
      .then((v) => { if (alive) setForm(v.context ?? EMPTY); })
      .catch(() => { if (alive) setError(t("workContext.loadFailed")); })
      .finally(() => { if (alive) setLoaded(true); });
    return () => { alive = false; };
  }, [projectId, t]);

  function toggle(tool: AiTool) {
    setForm((f) => ({
      ...f,
      ai_tools: f.ai_tools.includes(tool) ? f.ai_tools.filter((x) => x !== tool) : [...f.ai_tools, tool],
    }));
  }

  async function save(): Promise<{ markdown: string | null; name: string } | null> {
    setBusy(true); setError(null); setStatus(null);
    try {
      const view = await saveWorkContext(projectId, form);
      setStatus(t("workContext.saved"));
      return { markdown: view.markdown, name: view.upload_name };
    } catch {
      setError(t("workContext.saveFailed"));
      return null;
    } finally {
      setBusy(false);
    }
  }

  async function putIntoDiscovery() {
    const saved = await save();
    if (!saved) return;
    if (!saved.markdown) { setError(t("workContext.nothingToAttach")); return; }
    setBusy(true);
    const problem = await onAttach(new File([saved.markdown], saved.name, { type: "text/markdown" }));
    setBusy(false);
    if (problem) setError(t("workContext.attachFailed"));
    else setStatus(t("workContext.attached"));
  }

  const disabled = readOnly || busy || !loaded;
  return (
    <div className="fixed inset-0 z-30 bg-slate-900/40 flex items-center justify-center p-6" onClick={onClose}>
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-label={t("workContext.title")}
        tabIndex={-1}
        className="bg-white rounded-2xl p-6 max-w-lg w-full max-h-[90vh] overflow-y-auto shadow-xl outline-none"
        onClick={(e) => e.stopPropagation()}
      >
        <h2 className="font-bold text-lg">{t("workContext.title")}</h2>
        <p className="text-sm text-slate-600 mt-2">{t("workContext.intro")}</p>

        <label className="block mt-4 text-sm font-bold" htmlFor="wc-record">
          {t("workContext.recordLabel")}
        </label>
        <p className="text-xs text-slate-500">{t("workContext.recordHint")}</p>
        <textarea
          id="wc-record"
          className="mt-1 w-full rounded-lg border border-slate-300 p-2 text-sm"
          rows={2}
          maxLength={500}
          value={form.record_location}
          disabled={disabled}
          onChange={(e) => setForm((f) => ({ ...f, record_location: e.target.value }))}
        />

        <fieldset className="mt-4">
          <legend className="text-sm font-bold">{t("workContext.toolsLabel")}</legend>
          <div className="mt-1 flex flex-wrap gap-2">
            {AI_TOOLS.map((tool) => (
              <label key={tool} className="flex items-center gap-1 text-sm">
                <input type="checkbox" checked={form.ai_tools.includes(tool)} disabled={disabled}
                       onChange={() => toggle(tool)} />
                {t(TOOL_KEY[tool])}
              </label>
            ))}
          </div>
          <input
            aria-label={t("workContext.toolsNote")}
            placeholder={t("workContext.toolsNote")}
            className="mt-2 w-full rounded-lg border border-slate-300 p-2 text-sm"
            maxLength={300}
            value={form.ai_tools_note}
            disabled={disabled}
            onChange={(e) => setForm((f) => ({ ...f, ai_tools_note: e.target.value }))}
          />
        </fieldset>

        <p className="mt-3 text-xs text-slate-500">{t("workContext.howUsed")}</p>
        {status && <p role="status" className="mt-2 text-xs text-emerald-700">{status}</p>}
        {error && <p role="alert" className="mt-2 text-xs text-rose-600">{error}</p>}

        <div className="mt-5 flex justify-end gap-2">
          <button type="button" onClick={onClose}
                  className="px-4 py-2 text-sm rounded-lg border border-slate-300 text-slate-700">
            {t("workContext.close")}
          </button>
          {!readOnly && (
            <>
              <button type="button" onClick={() => void save()} disabled={disabled}
                      className="px-4 py-2 text-sm rounded-lg border border-violet-300 text-violet-700 font-bold disabled:opacity-50">
                {t("workContext.save")}
              </button>
              <button type="button" onClick={() => void putIntoDiscovery()} disabled={disabled}
                      className="px-4 py-2 text-sm rounded-lg bg-violet-600 hover:bg-violet-700 text-white font-bold disabled:opacity-50">
                {t("workContext.putIntoDiscovery")}
              </button>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
