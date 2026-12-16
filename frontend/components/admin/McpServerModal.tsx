"use client";
// frontend/components/admin/McpServerModal.tsx — add or edit an MCP server for document import.
import { useMemo, useState } from "react";
import { ApiError } from "@/lib/api/client";
import { errorMessage } from "@/lib/api/errorMessage";
import {
  MAX_JIRA_FIELDS, createMcpServer, updateMcpServer, type AdminMcpServer, type McpJiraField, type McpKind,
} from "@/lib/api/mcp";
import { useT } from "@/lib/i18n/provider";

/** The scopes a set of tools asks for — the same derivation as the backend's adapter, shown before
 *  saving so the admin sees what users will be asked to allow. The base scopes are not in the kind
 *  list; the saved server's `scopes` (from the backend) is the authoritative list. */
function toolScopes(kind: McpKind | undefined, tools: string[]): string[] {
  const out: string[] = [];
  for (const tool of kind?.tools ?? []) {
    if (!tools.includes(tool.name)) continue;
    for (const scope of tool.scopes) if (!out.includes(scope)) out.push(scope);
  }
  return out;
}

export function McpServerModal({ kinds, server, onSaved, onClose }: {
  kinds: McpKind[];
  /** Absent: a new server. */
  server?: AdminMcpServer;
  onSaved: () => void;
  onClose: () => void;
}) {
  const t = useT();
  const [kind, setKind] = useState(server?.kind ?? kinds[0]?.kind ?? "");
  const current = kinds.find((k) => k.kind === kind);
  const [name, setName] = useState(server?.name ?? current?.label ?? "");
  const [url, setUrl] = useState(server?.url ?? current?.default_url ?? "");
  const [tools, setTools] = useState<string[]>(server?.tools ?? current?.tools.map((x) => x.name) ?? []);
  const [jiraFields, setJiraFields] = useState<McpJiraField[]>(server?.jira_fields ?? []);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const scopes = useMemo(() => toolScopes(current, tools), [current, tools]);

  function pickKind(next: string) {
    const k = kinds.find((x) => x.kind === next);
    setKind(next);
    setName(k?.label ?? "");
    setUrl(k?.default_url ?? "");
    setTools(k?.tools.map((x) => x.name) ?? []);
    setJiraFields([]);
  }

  function setField(i: number, patch: Partial<McpJiraField>) {
    setJiraFields((prev) => prev.map((f, j) => (j === i ? { ...f, ...patch } : f)));
  }

  // The custom fields matter only when Jira import is possible at all.
  const jiraOn = current?.tools.some((x) => x.capability === "jira" && tools.includes(x.name)) ?? false;

  function toggle(tool: string) {
    setTools((prev) => prev.includes(tool) ? prev.filter((x) => x !== tool) : [...prev, tool]);
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const input = {
        name: name.trim(), kind, url: url.trim(), tools,
        jira_fields: jiraOn
          ? jiraFields.map((f) => ({ id: f.id.trim(), label: f.label.trim() })).filter((f) => f.id || f.label)
          : [],
      };
      if (server) await updateMcpServer(server.id, input);
      else await createMcpServer(input);
      onSaved();
      onClose();
    } catch (err) {
      // The registry's messages are sentences written for the admin (which field, why).
      setError(err instanceof ApiError ? errorMessage(t, err.detail) : t("err.generic"));
    } finally {
      setBusy(false);
    }
  }

  const capLabel = (cap: string) => (cap === "jira" ? t("mcp.capJira") : t("mcp.capConfluence"));

  return (
    <div className="fixed inset-0 z-30 flex items-center justify-center bg-slate-900/40 p-4">
      <div role="dialog" aria-modal="true" aria-labelledby="mcp-server-title"
           className="max-h-[90vh] w-full max-w-lg overflow-y-auto rounded-xl bg-white p-6 shadow-lg">
        <h2 id="mcp-server-title" className="text-lg font-bold">
          {server ? t("mcp.formTitleEdit") : t("mcp.formTitleAdd")}
        </h2>
        <form onSubmit={submit} className="mt-4 space-y-4">
          <div>
            <label htmlFor="mcp-kind" className="block text-sm font-medium">{t("mcp.formKind")}</label>
            <select id="mcp-kind" value={kind} disabled={!!server}
                    onChange={(e) => pickKind(e.target.value)}
                    className="mt-1 w-full rounded-lg border border-slate-200 bg-white p-2.5 text-sm">
              {kinds.map((k) => <option key={k.kind} value={k.kind}>{k.label}</option>)}
            </select>
          </div>
          <div>
            <label htmlFor="mcp-name" className="block text-sm font-medium">{t("mcp.formName")}</label>
            <input id="mcp-name" value={name} onChange={(e) => setName(e.target.value)}
                   className="mt-1 w-full rounded-lg border border-slate-200 p-2.5 text-sm" />
          </div>
          <div>
            <label htmlFor="mcp-url" className="block text-sm font-medium">{t("mcp.formUrl")}</label>
            <input id="mcp-url" value={url} onChange={(e) => setUrl(e.target.value)}
                   className="mt-1 w-full rounded-lg border border-slate-200 p-2.5 font-mono text-xs" />
          </div>
          <fieldset>
            <legend className="block text-sm font-medium">{t("mcp.formTools")}</legend>
            <div className="mt-1 space-y-1">
              {current?.tools.map((tool) => (
                <label key={tool.name} className="flex items-center gap-2 text-sm">
                  <input type="checkbox" checked={tools.includes(tool.name)}
                         onChange={() => toggle(tool.name)} />
                  <span className="font-mono text-xs">{tool.name}</span>
                  <span className="text-xs text-slate-500">
                    {capLabel(tool.capability)}{tool.optional ? ` ${t("mcp.optionalTool")}` : ""}
                  </span>
                </label>
              ))}
            </div>
            <p className="mt-1 text-xs text-slate-500">{t("mcp.formToolsHelp")}</p>
          </fieldset>
          {jiraOn && (
            <fieldset>
              <legend className="block text-sm font-medium">{t("mcp.formJiraFields")}</legend>
              <div className="mt-1 space-y-2">
                {jiraFields.map((f, i) => (
                  <div key={i} className="flex gap-2">
                    <input aria-label={`${t("mcp.formJiraFieldId")} ${i + 1}`} value={f.id}
                           placeholder="customfield_10010" onChange={(e) => setField(i, { id: e.target.value })}
                           className="w-44 rounded-lg border border-slate-200 p-2 font-mono text-xs" />
                    <input aria-label={`${t("mcp.formJiraFieldLabel")} ${i + 1}`} value={f.label}
                           onChange={(e) => setField(i, { label: e.target.value })}
                           className="flex-1 rounded-lg border border-slate-200 p-2 text-sm" />
                    <button type="button" onClick={() => setJiraFields((prev) => prev.filter((_, j) => j !== i))}
                            className="rounded-lg border border-slate-200 px-2 text-xs">
                      {t("mcp.formJiraFieldRemove")}
                    </button>
                  </div>
                ))}
              </div>
              {jiraFields.length < MAX_JIRA_FIELDS && (
                <button type="button" onClick={() => setJiraFields((prev) => [...prev, { id: "", label: "" }])}
                        className="mt-2 rounded-lg border border-slate-200 px-3 py-1 text-xs">
                  {t("mcp.formJiraFieldAdd")}
                </button>
              )}
              <p className="mt-1 text-xs text-slate-500">
                {t("mcp.formJiraFieldsHelp").replace("{n}", String(MAX_JIRA_FIELDS))}
              </p>
            </fieldset>
          )}
          <div>
            <p className="text-sm font-medium">{t("mcp.formScopes")}</p>
            <p className="mt-1 break-words font-mono text-xs text-slate-600">{scopes.join(" ") || "—"}</p>
          </div>
          {!server && <p className="text-xs text-amber-700">{t("mcp.formNewOff")}</p>}
          {error && (
            <p role="alert" className="rounded-lg bg-rose-50 px-3 py-2 text-sm text-rose-700">{error}</p>
          )}
          <div className="flex justify-end gap-2">
            <button type="button" onClick={onClose}
                    className="rounded-lg border border-slate-200 px-4 py-2 text-sm">
              {t("admin.commonCancel")}
            </button>
            <button type="submit" disabled={busy || !name.trim() || !url.trim() || tools.length === 0}
                    className="rounded-lg bg-violet-600 px-4 py-2 text-sm text-white hover:bg-violet-700 disabled:opacity-50">
              {t("mcp.formSave")}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
