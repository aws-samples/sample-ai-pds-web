// frontend/lib/api/mcp.ts — MCP document import: admin registry, a user's connections, search, import.
//
// Server ids are hex and site ids are UUIDs, so path segments need no escaping. A project id can be
// Hangul, so it is encoded (same as client.ts).
import { apiFetch } from "./http";

export type McpCapability = "confluence" | "jira";

/** `optional`: adds to an import (Jira comments) without being needed for it. */
export interface McpKindTool { name: string; capability: McpCapability; scopes: string[]; optional?: boolean }

/** A Jira custom field to include in imported issues (backend registry.JiraField). */
export interface McpJiraField { id: string; label: string }
export interface McpKind { kind: string; label: string; default_url: string; tools: McpKindTool[] }

export interface AdminMcpServer {
  id: string;
  name: string;
  kind: string;
  url: string;
  tools: string[];
  scopes: string[];
  capabilities: McpCapability[];
  enabled: boolean;
  created_at: string;
  created_by: string;
  updated_at: string;
  client_registered: boolean;
  jira_fields: McpJiraField[];
}

export interface McpServerInput {
  name: string; kind: string; url: string; tools: string[]; jira_fields: McpJiraField[];
}

/** Must match MAX_JIRA_FIELDS in backend/aipds/mcp/registry.py. */
export const MAX_JIRA_FIELDS = 10;
/** Must match MAX_CHILDREN in backend/aipds/mcp/atlassian.py. */
export const MAX_CHILD_ISSUES = 50;

export async function listMcpKinds(): Promise<McpKind[]> {
  return (await apiFetch<{ kinds: McpKind[] }>("/admin/mcp/kinds"))?.kinds ?? [];
}

export async function listAdminMcpServers(): Promise<AdminMcpServer[]> {
  return (await apiFetch<{ servers: AdminMcpServer[] }>("/admin/mcp/servers"))?.servers ?? [];
}

export async function createMcpServer(input: McpServerInput): Promise<AdminMcpServer> {
  const body = await apiFetch<{ server: AdminMcpServer }>("/admin/mcp/servers", {
    method: "POST", body: JSON.stringify(input),
  });
  return body!.server;
}

export async function updateMcpServer(id: string, input: McpServerInput): Promise<AdminMcpServer> {
  const body = await apiFetch<{ server: AdminMcpServer }>(`/admin/mcp/servers/${id}`, {
    method: "PUT", body: JSON.stringify(input),
  });
  return body!.server;
}

export async function setMcpServerEnabled(id: string, enabled: boolean): Promise<AdminMcpServer> {
  const body = await apiFetch<{ server: AdminMcpServer }>(`/admin/mcp/servers/${id}/enabled`, {
    method: "PUT", body: JSON.stringify({ enabled }),
  });
  return body!.server;
}

export async function deleteMcpServer(id: string): Promise<void> {
  await apiFetch(`/admin/mcp/servers/${id}`, { method: "DELETE" });
}

// ---- a user's own connections ----

export interface McpServer {
  id: string;
  name: string;
  kind: string;
  capabilities: McpCapability[];
  connected: boolean;
  connected_at: string | null;
}

export interface McpServerList {
  /** False when the deployment cannot store tokens: connecting would fail, so the screen says so. */
  available: boolean;
  servers: McpServer[];
}

export async function listMcpServers(): Promise<McpServerList> {
  return (await apiFetch<McpServerList>("/mcp/servers")) ?? { available: false, servers: [] };
}

export async function connectMcpServer(id: string): Promise<string> {
  const body = await apiFetch<{ authorize_url: string }>(`/mcp/servers/${id}/connect`, { method: "POST" });
  return body!.authorize_url;
}

export async function finishMcpConnect(state: string, code: string): Promise<string> {
  const body = await apiFetch<{ server_id: string }>("/mcp/oauth/callback", {
    method: "POST", body: JSON.stringify({ state, code }),
  });
  return body!.server_id;
}

export async function disconnectMcpServer(id: string): Promise<void> {
  await apiFetch(`/mcp/servers/${id}/connection`, { method: "DELETE" });
}

export interface McpSite { id: string; url: string; name: string }

export async function listMcpSites(id: string): Promise<McpSite[]> {
  return (await apiFetch<{ sites: McpSite[] }>(`/mcp/servers/${id}/sites`))?.sites ?? [];
}

export interface McpItem { kind: McpCapability; id: string; title: string; detail: string; updated: string }

export async function searchMcp(id: string, kind: McpCapability, siteId: string,
                                query: string): Promise<McpItem[]> {
  const body = await apiFetch<{ items: McpItem[] }>(`/mcp/servers/${id}/search`, {
    method: "POST", body: JSON.stringify({ kind, site_id: siteId, query }),
  });
  return body?.items ?? [];
}

/** Must match MAX_ITEMS in backend/aipds/routes/mcp_import.py. */
export const MAX_IMPORT_ITEMS = 10;

export interface McpImportResult {
  id: string;
  ok: boolean;
  error?: string;
  source_url?: string;
  path?: string;
  original?: string | null;
  duplicate?: boolean;
  truncated?: boolean;
}

export async function importMcpDocuments(pid: string, serverId: string, kind: McpCapability,
                                         siteId: string, ids: string[],
                                         includeChildren = false): Promise<McpImportResult[]> {
  const body = await apiFetch<{ results: McpImportResult[] }>(
    `/projects/${encodeURIComponent(pid)}/mcp/import`, {
      method: "POST",
      body: JSON.stringify({ server_id: serverId, kind, site_id: siteId, ids,
                             ...(kind === "jira" ? { include_children: includeChildren } : {}) }),
    });
  return body?.results ?? [];
}

// ---- returning from the consent screen ----

/** Where the callback page sends the user back to. sessionStorage, not the URL: the authorization
 *  server only returns `code` and `state`. Only same-origin paths are honoured. */
const RETURN_KEY = "aipds.mcp.return";

export function rememberMcpReturn(path: string): void {
  try { sessionStorage.setItem(RETURN_KEY, path); } catch { /* private mode: fall back to "/" */ }
}

export function takeMcpReturn(): string {
  let path: string | null = null;
  try {
    path = sessionStorage.getItem(RETURN_KEY);
    sessionStorage.removeItem(RETURN_KEY);
  } catch { /* ignore */ }
  return isSameOriginPath(path) ? path! : "/";
}

/** A path on this origin. Resolving it is the check: "//host" and "/\\host" both look like paths
 *  but browsers read them as another origin. */
function isSameOriginPath(path: string | null): boolean {
  if (!path || !path.startsWith("/")) return false;
  try {
    return new URL(path, window.location.origin).origin === window.location.origin;
  } catch {
    return false;
  }
}
