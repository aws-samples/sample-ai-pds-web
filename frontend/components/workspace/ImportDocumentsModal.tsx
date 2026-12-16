"use client";
// frontend/components/workspace/ImportDocumentsModal.tsx — import Jira issues / Confluence pages.
//
// The user picks documents; the backend fetches them with the user's own token and stores each as
// an upload (backend routes/mcp_import.py). What comes back is the same shape as an upload, so the
// parent turns it into attachment chips exactly like attached files.
import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError } from "@/lib/api/client";
import { errorMessage } from "@/lib/api/errorMessage";
import {
  MAX_CHILD_ISSUES, MAX_IMPORT_ITEMS, connectMcpServer, disconnectMcpServer, importMcpDocuments, listMcpServers,
  listMcpSites, rememberMcpReturn, searchMcp,
  type McpCapability, type McpImportResult, type McpItem, type McpServer, type McpServerList, type McpSite,
} from "@/lib/api/mcp";
import { useT } from "@/lib/i18n/provider";

/** The query the workspace page looks for to reopen this modal after the consent screen. */
export const MCP_IMPORT_QUERY = "mcpImport";

export function ImportDocumentsModal({ projectId, onClose, onImported }: {
  projectId: string;
  onClose: () => void;
  /** Successful imports, to become attachment chips. */
  onImported: (results: McpImportResult[]) => void;
}) {
  const t = useT();
  const dialogRef = useRef<HTMLDivElement>(null);
  const [list, setList] = useState<McpServerList | null>(null);
  const [serverId, setServerId] = useState<string>("");
  const [sites, setSites] = useState<McpSite[] | null>(null);
  const [siteId, setSiteId] = useState("");
  const [kind, setKind] = useState<McpCapability>("confluence");
  const [query, setQuery] = useState("");
  const [items, setItems] = useState<McpItem[] | null>(null);
  const [picked, setPicked] = useState<string[]>([]);
  const [busy, setBusy] = useState<"search" | "import" | "connect" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [needsConnect, setNeedsConnect] = useState(false);
  const [summary, setSummary] = useState<string | null>(null);
  const [includeChildren, setIncludeChildren] = useState(false);

  const server: McpServer | undefined = list?.servers.find((s) => s.id === serverId);

  useEffect(() => { dialogRef.current?.focus(); }, []);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);

  const showError = useCallback((err: unknown) => {
    if (err instanceof ApiError && (err.detail === "mcp_not_connected" || err.detail === "mcp_scope_missing")) {
      setNeedsConnect(true);
    }
    setError(err instanceof ApiError ? errorMessage(t, err.detail) : t("err.generic"));
  }, [t]);

  useEffect(() => {
    listMcpServers().then((l) => {
      setList(l);
      setServerId((cur) => cur || l.servers[0]?.id || "");
    }).catch(showError);
  }, [showError]);

  // Sites, once the user is connected to the chosen server.
  useEffect(() => {
    setSites(null);
    setItems(null);
    setPicked([]);
    setNeedsConnect(false);
    if (!server) return;
    if (!server.connected) { setNeedsConnect(true); return; }
    setKind(server.capabilities[0] ?? "confluence");
    listMcpSites(server.id).then((s) => {
      setSites(s);
      setSiteId(s[0]?.id ?? "");
    }).catch(showError);
  }, [server, showError]);

  async function connect() {
    if (!server) return;
    setBusy("connect");
    setError(null);
    try {
      const url = await connectMcpServer(server.id);
      rememberMcpReturn(`${window.location.pathname}?${MCP_IMPORT_QUERY}=1`);
      window.location.assign(url);
    } catch (err) {
      showError(err);
      setBusy(null);
    }
  }

  async function disconnect() {
    if (!server) return;
    await disconnectMcpServer(server.id).catch(showError);
    setList(await listMcpServers());
  }

  async function search(e?: React.FormEvent) {
    e?.preventDefault();
    if (!server || !siteId) return;
    setBusy("search");
    setError(null);
    setSummary(null);
    try {
      setItems(await searchMcp(server.id, kind, siteId, query));
      setPicked([]);
    } catch (err) {
      showError(err);
    } finally {
      setBusy(null);
    }
  }

  function toggle(id: string) {
    setPicked((prev) => prev.includes(id) ? prev.filter((x) => x !== id)
      : prev.length >= MAX_IMPORT_ITEMS ? prev : [...prev, id]);
  }

  async function runImport() {
    if (!server || !siteId || picked.length === 0) return;
    setBusy("import");
    setError(null);
    try {
      const results = await importMcpDocuments(projectId, server.id, kind, siteId, picked, includeChildren);
      const ok = results.filter((r) => r.ok);
      onImported(ok);
      const fail = results.length - ok.length;
      setSummary(fail === 0
        ? t("mcp.importDone").replace("{n}", String(ok.length))
        : t("mcp.importPartial").replace("{ok}", String(ok.length)).replace("{fail}", String(fail)));
      setPicked([]);
    } catch (err) {
      showError(err);
    } finally {
      setBusy(null);
    }
  }

  const capLabel = (cap: McpCapability) => (cap === "jira" ? t("mcp.capJira") : t("mcp.capConfluence"));

  return (
    <div className="fixed inset-0 z-30 flex items-center justify-center bg-slate-900/40 p-4"
         onClick={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div ref={dialogRef} tabIndex={-1} role="dialog" aria-modal="true" aria-labelledby="mcp-import-title"
           className="flex max-h-[85vh] w-full max-w-2xl flex-col rounded-xl bg-white p-6 shadow-lg outline-none">
        <div className="flex items-start justify-between gap-4">
          <h2 id="mcp-import-title" className="text-lg font-bold">{t("mcp.importTitle")}</h2>
          <button type="button" onClick={onClose} aria-label={t("mcp.close")}
                  className="-mr-2 -mt-1 rounded-lg px-2 py-1 text-xl leading-none text-slate-500 hover:bg-slate-100">
            ×
          </button>
        </div>
        <p className="mt-1 text-xs text-slate-500">{t("mcp.importHelp")}</p>

        {list && !list.available && <p className="mt-4 text-sm text-amber-700">{t("mcp.unavailable")}</p>}
        {list && list.available && list.servers.length === 0 && (
          <p className="mt-4 text-sm text-slate-500">{t("mcp.noServers")}</p>
        )}

        {list?.available && server && (
          <div className="mt-4 flex flex-wrap items-center gap-2 text-sm">
            {list.servers.length > 1 && (
              <select aria-label={t("mcp.formName")} value={serverId} onChange={(e) => setServerId(e.target.value)}
                      className="rounded-lg border border-slate-200 bg-white p-2 text-sm">
                {list.servers.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
              </select>
            )}
            {server.connected && server.connected_at && (
              <span className="text-xs text-slate-500">
                {t("mcp.connectedSince").replace("{date}", new Date(server.connected_at).toLocaleDateString())}
              </span>
            )}
            {server.connected && (
              <button type="button" onClick={() => void disconnect()} className="text-xs text-slate-500 underline">
                {t("mcp.disconnect")}
              </button>
            )}
          </div>
        )}

        {list?.available && server && needsConnect && (
          <div className="mt-4 rounded-lg border border-violet-200 bg-violet-50 p-4">
            <p className="text-sm text-slate-700">{t("mcp.connectHelp")}</p>
            <button type="button" onClick={() => void connect()} disabled={busy === "connect"}
                    className="mt-3 rounded-lg bg-violet-600 px-4 py-2 text-sm text-white hover:bg-violet-700 disabled:opacity-50">
              {server.connected ? t("mcp.reconnect") : t("mcp.connect").replace("{name}", server.name)}
            </button>
          </div>
        )}

        {server?.connected && !needsConnect && sites && (
          <form onSubmit={(e) => void search(e)} className="mt-4 space-y-3">
            <div className="flex flex-wrap gap-2">
              {sites.length > 1 && (
                <select aria-label={t("mcp.site")} value={siteId} onChange={(e) => setSiteId(e.target.value)}
                        className="rounded-lg border border-slate-200 bg-white p-2 text-sm">
                  {sites.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
                </select>
              )}
              <div role="tablist" className="flex gap-1">
                {server.capabilities.map((cap) => (
                  <button key={cap} type="button" role="tab" aria-selected={kind === cap}
                          onClick={() => { setKind(cap); setItems(null); setPicked([]); }}
                          className={kind === cap
                            ? "rounded-lg bg-violet-600 px-3 py-2 text-xs text-white"
                            : "rounded-lg border border-slate-200 px-3 py-2 text-xs"}>
                    {capLabel(cap)}
                  </button>
                ))}
              </div>
            </div>
            <div className="flex gap-2">
              <input value={query} onChange={(e) => setQuery(e.target.value)}
                     placeholder={t("mcp.searchPlaceholder")} aria-label={t("mcp.search")}
                     className="flex-1 rounded-lg border border-slate-200 p-2 text-sm" />
              <button type="submit" disabled={busy !== null}
                      className="rounded-lg border border-slate-200 px-4 py-2 text-sm disabled:opacity-50">
                {busy === "search" ? t("mcp.searching") : t("mcp.search")}
              </button>
            </div>
          </form>
        )}

        {items && (
          <div className="mt-3 min-h-0 flex-1 overflow-y-auto rounded-lg border border-slate-100">
            {items.length === 0 && <p className="p-4 text-sm text-slate-500">{t("mcp.noResults")}</p>}
            {items.map((item) => (
              <label key={item.id} className="flex cursor-pointer items-start gap-3 border-b border-slate-100 px-3 py-2 text-sm last:border-0">
                <input type="checkbox" className="mt-1" checked={picked.includes(item.id)}
                       onChange={() => toggle(item.id)} />
                <span className="min-w-0">
                  <span className="block truncate">{item.title}</span>
                  {item.detail && <span className="text-xs text-slate-500">{item.detail}</span>}
                </span>
              </label>
            ))}
          </div>
        )}
        {items && kind === "jira" && (
          <label className="mt-2 flex items-center gap-2 text-sm">
            <input type="checkbox" checked={includeChildren} onChange={(e) => setIncludeChildren(e.target.checked)} />
            {t("mcp.includeChildren").replace("{n}", String(MAX_CHILD_ISSUES))}
          </label>
        )}
        {picked.length >= MAX_IMPORT_ITEMS && (
          <p className="mt-2 text-xs text-amber-700">{t("mcp.maxItems").replace("{n}", String(MAX_IMPORT_ITEMS))}</p>
        )}

        {summary && <p role="status" className="mt-3 text-sm text-emerald-700">{summary}</p>}
        {error && <p role="alert" className="mt-3 rounded-lg bg-rose-50 px-3 py-2 text-sm text-rose-700">{error}</p>}

        <div className="mt-4 flex justify-end gap-2">
          <button type="button" onClick={onClose} className="rounded-lg border border-slate-200 px-4 py-2 text-sm">
            {t("mcp.close")}
          </button>
          <button type="button" onClick={() => void runImport()} disabled={busy !== null || picked.length === 0}
                  className="rounded-lg bg-violet-600 px-4 py-2 text-sm text-white hover:bg-violet-700 disabled:opacity-50">
            {busy === "import" ? t("mcp.importing") : t("mcp.importSelected").replace("{n}", String(picked.length))}
          </button>
        </div>
      </div>
    </div>
  );
}
