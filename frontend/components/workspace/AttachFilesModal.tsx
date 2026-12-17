"use client";
// frontend/components/workspace/AttachFilesModal.tsx
import { useEffect, useRef, useState } from "react";
import { useT } from "@/lib/i18n/provider";
import type { McpCapability } from "@/lib/api/mcp";
import {
  WORKSPACE_UPLOAD_RULES, uploadProblemText, type UploadProblem, type UploadRules,
} from "@/lib/uploads";

type Row = { id: number; name: string; problem: UploadProblem | null; done: boolean };

/**
 * The attachment modal opened by 📎 — shows what can be attached and how the AI receives it
 * **before** the user picks, and shows the result and failure reason for each file.
 *
 * It mounts each time it opens (the parent draws it only when `open`) — the previous list
 * does not linger. Uploads in progress run to completion even if it is closed: putting them
 * into chips is done by `onUpload` (the parent).
 *
 * The look and the closing rules (backdrop click, Escape) follow ImportProjectButton's modal.
 */
export function AttachFilesModal({
  onClose, onUpload, onOpenImport, importKinds = [], rules = WORKSPACE_UPLOAD_RULES,
}: {
  onClose: () => void;
  /** Opens the Jira or Confluence import instead of picking files. */
  onOpenImport?: (kind: McpCapability) => void;
  /** The kinds the servers an admin turned on can import — one button each. Empty hides them. */
  importKinds?: McpCapability[];
  /** What this entry point accepts and how it is explained — the build chat takes only images
   *  and Markdown (lib/uploads.ts BUILD_ATTACH_RULES). */
  rules?: UploadRules;
  /** Upload one file and put it in an attachment chip. Returns the reason on failure, null on
   *  success. */
  onUpload: (file: File) => Promise<UploadProblem | null>;
}) {
  const t = useT();
  const dialogRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const nextId = useRef(0);
  const [rows, setRows] = useState<Row[]>([]);
  const [dragging, setDragging] = useState(false);

  // Only once on open — merged with the effect below, it would steal focus to the dialog
  // every time the parent redraws (every frame while streaming).
  useEffect(() => {
    dialogRef.current?.focus();
  }, []);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [onClose]);

  async function add(files: File[]) {
    const added = files.map((f) => ({ id: nextId.current++, file: f }));
    setRows((prev) => [...prev, ...added.map(({ id, file }) =>
      ({ id, name: file.name, problem: null, done: false }))]);
    // One at a time — chips stack up in the order picked.
    for (const { id, file } of added) {
      const problem = await onUpload(file);
      setRows((prev) => prev.map((r) => (r.id === id ? { ...r, problem, done: true } : r)));
    }
  }

  return (
    <div
      className="fixed inset-0 z-30 bg-slate-900/40 flex items-center justify-center p-6"
      onClick={onClose}
    >
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-label={t("upload.title")}
        tabIndex={-1}
        className="bg-white rounded-2xl p-6 max-w-lg w-full max-h-[90vh] overflow-y-auto shadow-xl outline-none"
        onClick={(e) => e.stopPropagation()}
      >
        <h2 className="font-bold text-lg">{t("upload.title")}</h2>
        <p className="text-sm text-slate-600 mt-2">{t(rules.introKey)}</p>

        <dl className="mt-3 space-y-1 text-sm">
          {rules.groups.map((g) => (
            <div key={g.label} className="flex gap-2">
              <dt className="shrink-0 w-32 text-slate-500">{t(g.label)}</dt>
              <dd className="text-slate-700 font-mono text-xs leading-5">{g.extensions.join(" ")}</dd>
            </div>
          ))}
        </dl>
        <ul className="mt-3 space-y-1 text-xs text-slate-500 list-disc pl-4">
          <li>{t(rules.howReadKey)}</li>
          <li>{t(rules.limitKey).replace("{mb}", String(rules.maxBytes / (1024 * 1024)))}</li>
        </ul>
        {/* Observed (workshop runs): confidential originals and documents carrying people's real
            names were attached whole. What is attached is read by the AI, can be quoted in the
            Discovery documents, and travels with the project export and the handoff package. */}
        <p className="mt-3 text-xs text-amber-800 bg-amber-50 border border-amber-200 rounded-lg px-3 py-2">
          {t(rules.noticeKey)}
        </p>

        <div
          data-testid="attach-drop-zone"
          onDragOver={(e) => {
            e.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => {
            e.preventDefault();
            e.stopPropagation();
            setDragging(false);
            void add(Array.from(e.dataTransfer.files));
          }}
          className={`mt-4 rounded-xl border-2 border-dashed px-4 py-6 text-center text-sm ${
            dragging ? "border-violet-500 bg-violet-50" : "border-slate-300"}`}
        >
          <p className="text-slate-500">{t("upload.dropHere")}</p>
          <button
            type="button"
            onClick={() => inputRef.current?.click()}
            className="mt-2 px-4 py-2 text-sm rounded-lg border border-violet-300 text-violet-700 hover:bg-violet-50 font-bold"
          >
            {t("upload.pick")}
          </button>
          <input
            ref={inputRef}
            type="file"
            hidden
            multiple
            accept={rules.accept}
            onChange={(e) => {
              const files = Array.from(e.target.files ?? []);
              e.target.value = ""; // allow re-selecting the same file
              if (files.length) void add(files);
            }}
          />
        </div>

        {rows.length > 0 && (
          <ul className="mt-4 space-y-1.5 text-sm" aria-label={t("upload.listLabel")}>
            {rows.map((r) => (
              <li key={r.id} className="flex items-start gap-2">
                <span aria-hidden="true">{!r.done ? "⏳" : r.problem ? "⚠️" : "✅"}</span>
                <span className="min-w-0">
                  <span className="break-all">{r.name}</span>
                  <span className={`block text-xs ${r.problem ? "text-rose-600" : "text-slate-500"}`}>
                    {!r.done ? t("upload.uploading")
                      : r.problem ? uploadProblemText(t, r.problem, rules.maxBytes)
                        : t("upload.attached")}
                  </span>
                </span>
              </li>
            ))}
          </ul>
        )}

        <div className="mt-5 flex items-center justify-between gap-2">
          {onOpenImport && importKinds.length > 0 ? (
            <div className="flex flex-wrap gap-2">
              {importKinds.map((kind) => (
                <button
                  key={kind}
                  type="button"
                  onClick={() => onOpenImport(kind)}
                  className="px-3 py-2 text-sm rounded-lg border border-slate-200 text-slate-700 hover:bg-slate-50"
                >
                  {t(kind === "jira" ? "mcp.importOpenJira" : "mcp.importOpenConfluence")}
                </button>
              ))}
            </div>
          ) : <span />}
          <button
            type="button"
            onClick={onClose}
            className="px-4 py-2 text-sm rounded-lg bg-violet-600 hover:bg-violet-700 text-white font-bold"
          >
            {t("upload.close")}
          </button>
        </div>
      </div>
    </div>
  );
}
