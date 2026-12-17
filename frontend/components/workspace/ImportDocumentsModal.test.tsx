// frontend/components/workspace/ImportDocumentsModal.test.tsx
import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { server } from "@/test/msw/server";
import { API_BASE_URL } from "@/lib/api/client";
import { takeMcpReturn } from "@/lib/api/mcp";
import { ImportDocumentsModal, importKindFromQuery } from "./ImportDocumentsModal";
import { AttachFilesModal } from "./AttachFilesModal";

const SERVER = { id: "srv1", name: "Atlassian", kind: "atlassian", capabilities: ["confluence", "jira"] };

function servers(connected: boolean, available = true, extra: object[] = []) {
  server.use(http.get(`${API_BASE_URL}/mcp/servers`, () => HttpResponse.json({
    available, servers: [{ ...SERVER, connected, connected_at: connected ? "2026-12-16T00:00:00Z" : null }, ...extra],
  })));
}

afterEach(() => vi.restoreAllMocks());

describe("ImportDocumentsModal", () => {
  it("offers to connect and remembers where to come back to", async () => {
    const user = userEvent.setup();
    servers(false);
    server.use(http.post(`${API_BASE_URL}/mcp/servers/srv1/connect`, () =>
      HttpResponse.json({ authorize_url: "https://auth.example.com/authorize?x=1" })));
    const assign = vi.fn();
    vi.spyOn(window, "location", "get").mockReturnValue({
      ...window.location, pathname: "/projects/p1/workspace", assign,
    } as Location);
    render(<ImportDocumentsModal projectId="p1" kind="jira" onClose={vi.fn()} onImported={vi.fn()} />);
    await user.click(await screen.findByRole("button", { name: "Atlassian 연결" }));
    await waitFor(() => expect(assign).toHaveBeenCalledWith("https://auth.example.com/authorize?x=1"));
    expect(takeMcpReturn()).toBe("/projects/p1/workspace?mcpImport=jira");
  });

  it("searches, imports the picked documents and hands them back as uploads", async () => {
    const user = userEvent.setup();
    servers(true);
    let importBody: any;
    server.use(
      http.get(`${API_BASE_URL}/mcp/servers/srv1/sites`, () =>
        HttpResponse.json({ sites: [{ id: "site-1", url: "https://acme.example.net", name: "acme.example.net" }] })),
      http.post(`${API_BASE_URL}/mcp/servers/srv1/search`, () => HttpResponse.json({ items: [
        { kind: "confluence", id: "101", title: "Login flow", detail: "Team", updated: "" },
        { kind: "confluence", id: "102", title: "Error codes", detail: "Team", updated: "" },
      ] })),
      http.post(`${API_BASE_URL}/projects/p1/mcp/import`, async ({ request }) => {
        importBody = await request.json();
        return HttpResponse.json({ results: [
          { id: "101", ok: true, path: "uploads/aa/Login-flow.md", original: null, duplicate: false },
          { id: "102", ok: false, error: "mcp_call_failed" },
        ] });
      }),
    );
    const onImported = vi.fn();
    render(<ImportDocumentsModal projectId="p1" kind="confluence" onClose={vi.fn()} onImported={onImported} />);
    expect(screen.getByRole("heading", { name: "Confluence 페이지 가져오기" })).toBeInTheDocument();
    await user.click(await screen.findByRole("button", { name: "검색" }));
    await user.click(await screen.findByLabelText(/Login flow/));
    await user.click(screen.getByLabelText(/Error codes/));
    await user.click(screen.getByRole("button", { name: "선택한 2개 가져오기" }));
    expect(importBody).toEqual({ server_id: "srv1", kind: "confluence", site_id: "site-1", ids: ["101", "102"] });
    expect(onImported).toHaveBeenCalledWith([expect.objectContaining({ id: "101", path: "uploads/aa/Login-flow.md" })]);
    expect(await screen.findByRole("status")).toHaveTextContent("1개를 가져오고 1개는 가져오지 못했습니다.");
  });

  it("asks to reconnect when the token is gone", async () => {
    const user = userEvent.setup();
    servers(true);
    server.use(
      http.get(`${API_BASE_URL}/mcp/servers/srv1/sites`, () =>
        HttpResponse.json({ detail: "mcp_not_connected" }, { status: 409 })),
    );
    render(<ImportDocumentsModal projectId="p1" kind="confluence" onClose={vi.fn()} onImported={vi.fn()} />);
    expect(await screen.findByRole("alert")).toHaveTextContent("연결이 끊어졌습니다");
    expect(screen.getByRole("button", { name: "다시 연결" })).toBeInTheDocument();
    void user;
  });

  it("says so when the deployment cannot store tokens", async () => {
    servers(false, false);
    render(<ImportDocumentsModal projectId="p1" kind="confluence" onClose={vi.fn()} onImported={vi.fn()} />);
    expect(await screen.findByText(/토큰 암호화 키가 설정되지 않음/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /연결/ })).not.toBeInTheDocument();
  });
});

describe("ImportDocumentsModal Jira options and closing", () => {
  it("sends include_children for Jira when the box is ticked", async () => {
    const user = userEvent.setup();
    servers(true);
    let importBody: any;
    server.use(
      http.get(`${API_BASE_URL}/mcp/servers/srv1/sites`, () =>
        HttpResponse.json({ sites: [{ id: "site-1", url: "https://acme.example.net", name: "acme.example.net" }] })),
      http.post(`${API_BASE_URL}/mcp/servers/srv1/search`, () => HttpResponse.json({ items: [
        { kind: "jira", id: "ABC-1", title: "ABC-1 Login epic", detail: "To Do", updated: "" },
      ] })),
      http.post(`${API_BASE_URL}/projects/p1/mcp/import`, async ({ request }) => {
        importBody = await request.json();
        return HttpResponse.json({ results: [{ id: "ABC-1", ok: true, path: "uploads/bb/ABC-1.md" }] });
      }),
    );
    render(<ImportDocumentsModal projectId="p1" kind="jira" onClose={vi.fn()} onImported={vi.fn()} />);
    expect(screen.queryByRole("tab")).not.toBeInTheDocument();
    await user.click(await screen.findByRole("button", { name: "검색" }));
    await user.click(await screen.findByLabelText(/Login epic/));
    await user.click(screen.getByLabelText(/하위 이슈도 함께/));
    await user.click(screen.getByRole("button", { name: "선택한 1개 가져오기" }));
    expect(importBody).toEqual({ server_id: "srv1", kind: "jira", site_id: "site-1", ids: ["ABC-1"],
                                 include_children: true });
  });

  it("closes from the header button", async () => {
    const user = userEvent.setup();
    servers(false);
    const onClose = vi.fn();
    render(<ImportDocumentsModal projectId="p1" kind="confluence" onClose={onClose} onImported={vi.fn()} />);
    const [header] = screen.getAllByRole("button", { name: "닫기" });
    await user.click(header);
    expect(onClose).toHaveBeenCalled();
  });
});

describe("AttachFilesModal import entry", () => {
  it("shows one import button per offered kind", async () => {
    const user = userEvent.setup();
    const { unmount } = render(<AttachFilesModal onClose={vi.fn()} onUpload={vi.fn()} onOpenImport={vi.fn()} />);
    expect(screen.queryByRole("button", { name: /에서 가져오기/ })).not.toBeInTheDocument();
    unmount();
    const onOpenImport = vi.fn();
    render(<AttachFilesModal onClose={vi.fn()} onUpload={vi.fn()} onOpenImport={onOpenImport}
                             importKinds={["jira", "confluence"]} />);
    await user.click(screen.getByRole("button", { name: "Jira에서 가져오기" }));
    expect(onOpenImport).toHaveBeenLastCalledWith("jira");
    await user.click(screen.getByRole("button", { name: "Confluence에서 가져오기" }));
    expect(onOpenImport).toHaveBeenLastCalledWith("confluence");
  });
});

describe("ImportDocumentsModal kinds", () => {
  it("lists only the servers that offer the chosen kind", async () => {
    servers(false, true, [{ id: "srv2", name: "Wiki only", kind: "atlassian", capabilities: ["confluence"],
                            connected: false, connected_at: null }]);
    const { unmount } = render(<ImportDocumentsModal projectId="p1" kind="jira" onClose={vi.fn()} onImported={vi.fn()} />);
    expect(await screen.findByRole("button", { name: "Atlassian 연결" })).toBeInTheDocument();
    expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
    unmount();
    render(<ImportDocumentsModal projectId="p1" kind="confluence" onClose={vi.fn()} onImported={vi.fn()} />);
    expect(await screen.findByRole("combobox")).toHaveTextContent("Wiki only");
  });

  it("reads the kind back from the return query", () => {
    expect(importKindFromQuery("jira")).toBe("jira");
    expect(importKindFromQuery("confluence")).toBe("confluence");
    expect(importKindFromQuery("1")).toBe("confluence");
  });
});

describe("takeMcpReturn", () => {
  it("only hands back paths on this origin", async () => {
    const { rememberMcpReturn } = await import("@/lib/api/mcp");
    for (const bad of ["//evil.example.com/x", "/\\evil.example.com/x", "https://evil.example.com/"]) {
      rememberMcpReturn(bad);
      expect(takeMcpReturn()).toBe("/");
    }
    rememberMcpReturn("/projects/p1/workspace?mcpImport=1");
    expect(takeMcpReturn()).toBe("/projects/p1/workspace?mcpImport=1");
    // Single use.
    expect(takeMcpReturn()).toBe("/");
  });
});
