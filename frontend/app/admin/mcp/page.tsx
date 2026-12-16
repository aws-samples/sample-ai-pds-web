"use client";
// frontend/app/admin/mcp/page.tsx — MCP servers for document import (admin only).
import { useCallback, useEffect, useState } from "react";
import { AppHeader } from "@/components/AppHeader";
import { McpServerModal } from "@/components/admin/McpServerModal";
import { ApiError } from "@/lib/api/client";
import { errorMessage } from "@/lib/api/errorMessage";
import {
  deleteMcpServer, listAdminMcpServers, listMcpKinds, setMcpServerEnabled,
  type AdminMcpServer, type McpKind,
} from "@/lib/api/mcp";
import { useT } from "@/lib/i18n/provider";

export default function AdminMcpPage() {
  const t = useT();
  const [servers, setServers] = useState<AdminMcpServer[] | null>(null);
  const [kinds, setKinds] = useState<McpKind[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState<AdminMcpServer | "new" | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);

  const reload = useCallback(async () => {
    setError(null);
    try {
      const [s, k] = await Promise.all([listAdminMcpServers(), listMcpKinds()]);
      setServers(s);
      setKinds(k);
    } catch (err) {
      // A 403 is a pm who typed the URL — the middleware is only a UX gate (same as admin/models).
      setError(err instanceof ApiError && err.status === 403 ? t("admin.needAdmin") : t("mcp.adminLoadFailed"));
      setServers([]);
    }
  }, [t]);

  useEffect(() => { void reload(); }, [reload]);

  async function act(id: string, work: () => Promise<unknown>) {
    setBusyId(id);
    setError(null);
    try {
      await work();
      await reload();
    } catch (err) {
      setError(err instanceof ApiError ? errorMessage(t, err.detail) : t("err.generic"));
    } finally {
      setBusyId(null);
    }
  }

  function remove(server: AdminMcpServer) {
    if (!window.confirm(t("mcp.deleteConfirm").replace("{name}", server.name))) return;
    void act(server.id, () => deleteMcpServer(server.id));
  }

  const capLabel = (cap: string) => (cap === "jira" ? t("mcp.capJira") : t("mcp.capConfluence"));

  return (
    <>
      <AppHeader activeTab="projects" />
      <main className="mx-auto max-w-7xl px-6 py-8">
        <div className="mb-6 flex items-start justify-between gap-4">
          <div>
            <h1 className="text-2xl font-bold">{t("mcp.adminTitle")}</h1>
            <p className="mt-1 max-w-3xl text-sm text-slate-500">{t("mcp.adminSubtitle")}</p>
          </div>
          <button type="button" onClick={() => setEditing("new")} disabled={kinds.length === 0}
                  className="shrink-0 rounded-lg bg-violet-600 px-4 py-2 text-sm text-white hover:bg-violet-700 disabled:opacity-50">
            {t("mcp.adminAdd")}
          </button>
        </div>

        {error && (
          <p role="alert" className="mb-4 rounded-lg bg-rose-50 px-4 py-3 text-sm text-rose-700">{error}</p>
        )}
        {servers === null && <p className="text-sm text-slate-400">{t("admin.commonLoading")}</p>}
        {servers !== null && servers.length === 0 && !error && (
          <p className="text-sm text-slate-500">{t("mcp.adminEmpty")}</p>
        )}
        {servers !== null && servers.length > 0 && (
          <>
            <table className="w-full text-left text-sm">
              <thead className="border-b border-slate-200 text-xs text-slate-500">
                <tr>
                  <th className="py-2 pr-4 font-medium">{t("mcp.colName")}</th>
                  <th className="py-2 pr-4 font-medium">{t("mcp.colUrl")}</th>
                  <th className="py-2 pr-4 font-medium">{t("mcp.colAllowed")}</th>
                  <th className="py-2 pr-4 font-medium">{t("mcp.colStatus")}</th>
                  <th className="py-2" />
                </tr>
              </thead>
              <tbody>
                {servers.map((s) => (
                  <tr key={s.id} className="border-b border-slate-100 align-top">
                    <td className="py-3 pr-4 font-medium">{s.name}</td>
                    <td className="py-3 pr-4 font-mono text-xs text-slate-600">{s.url}</td>
                    <td className="py-3 pr-4 text-xs">
                      {s.capabilities.length ? s.capabilities.map(capLabel).join(", ") : t("mcp.capNone")}
                    </td>
                    <td className="py-3 pr-4">
                      <span className={s.enabled
                        ? "rounded-full bg-emerald-50 px-2 py-0.5 text-xs text-emerald-700"
                        : "rounded-full bg-slate-100 px-2 py-0.5 text-xs text-slate-600"}>
                        {s.enabled ? t("mcp.statusOn") : t("mcp.statusOff")}
                      </span>
                    </td>
                    <td className="py-3 text-right whitespace-nowrap">
                      <button type="button" disabled={busyId === s.id}
                              onClick={() => void act(s.id, () => setMcpServerEnabled(s.id, !s.enabled))}
                              className="rounded-lg border border-slate-200 px-3 py-1 text-xs disabled:opacity-50">
                        {s.enabled ? t("mcp.turnOff") : t("mcp.turnOn")}
                      </button>
                      <button type="button" onClick={() => setEditing(s)}
                              className="ml-2 rounded-lg border border-slate-200 px-3 py-1 text-xs">
                        {t("mcp.edit")}
                      </button>
                      <button type="button" disabled={busyId === s.id} onClick={() => remove(s)}
                              className="ml-2 rounded-lg border border-rose-200 px-3 py-1 text-xs text-rose-700 disabled:opacity-50">
                        {t("mcp.delete")}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="mt-4 text-xs text-slate-500">{t("mcp.adminOffNote")}</p>
          </>
        )}

        {editing && (
          <McpServerModal kinds={kinds} server={editing === "new" ? undefined : editing}
                          onSaved={reload} onClose={() => setEditing(null)} />
        )}
      </main>
    </>
  );
}
