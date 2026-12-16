// frontend/components/admin/McpServerModal.test.tsx
import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { server } from "@/test/msw/server";
import { API_BASE_URL } from "@/lib/api/client";
import type { McpKind } from "@/lib/api/mcp";
import { McpServerModal } from "./McpServerModal";

const KINDS: McpKind[] = [{
  kind: "atlassian", label: "Atlassian (Jira, Confluence)", default_url: "https://mcp.example.com/v2/mcp",
  tools: [
    { name: "searchJiraIssuesUsingJql", capability: "jira", scopes: ["search:jira:agent-interface"] },
    { name: "getJiraIssue", capability: "jira", scopes: ["read:jira:agent-interface"] },
    { name: "listJiraIssueComments", capability: "jira", scopes: ["read:jira:agent-interface"], optional: true },
  ],
}];

describe("McpServerModal", () => {
  it("starts from the kind's defaults and shows the scopes the tools ask for", async () => {
    const user = userEvent.setup();
    let body: any;
    server.use(http.post(`${API_BASE_URL}/admin/mcp/servers`, async ({ request }) => {
      body = await request.json();
      return HttpResponse.json({ server: { id: "x", ...body } }, { status: 201 });
    }));
    const onSaved = vi.fn();
    render(<McpServerModal kinds={KINDS} onSaved={onSaved} onClose={vi.fn()} />);
    expect(screen.getByText("search:jira:agent-interface read:jira:agent-interface")).toBeInTheDocument();
    await user.click(screen.getByLabelText(/getJiraIssue/));
    await user.click(screen.getByLabelText(/listJiraIssueComments/));
    expect(screen.getByText("search:jira:agent-interface")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "저장" }));
    expect(body).toEqual({ name: "Atlassian (Jira, Confluence)", kind: "atlassian",
                           url: "https://mcp.example.com/v2/mcp", tools: ["searchJiraIssuesUsingJql"],
                           jira_fields: [] });
    expect(onSaved).toHaveBeenCalled();
  });

  it("keeps the modal open with the registry's message on a refusal", async () => {
    const user = userEvent.setup();
    server.use(http.post(`${API_BASE_URL}/admin/mcp/servers`, () =>
      HttpResponse.json({ detail: "the URL must start with https://" }, { status: 400 })));
    const onClose = vi.fn();
    render(<McpServerModal kinds={KINDS} onSaved={vi.fn()} onClose={onClose} />);
    await user.click(screen.getByRole("button", { name: "저장" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("the URL must start with https://");
    expect(onClose).not.toHaveBeenCalled();
  });

  it("sends the Jira custom fields the admin adds", async () => {
    const user = userEvent.setup();
    let body: any;
    server.use(http.post(`${API_BASE_URL}/admin/mcp/servers`, async ({ request }) => {
      body = await request.json();
      return HttpResponse.json({ server: { id: "x", ...body } }, { status: 201 });
    }));
    render(<McpServerModal kinds={KINDS} onSaved={vi.fn()} onClose={vi.fn()} />);
    expect(screen.getByText(/\(선택\)/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "필드 추가" }));
    await user.type(screen.getByLabelText("필드 ID 1"), "customfield_10010");
    await user.type(screen.getByLabelText("표시 이름 1"), "인수 조건");
    await user.click(screen.getByRole("button", { name: "필드 추가" }));
    await user.click(screen.getByRole("button", { name: "저장" }));
    // The empty second row is dropped rather than sent.
    expect(body.jira_fields).toEqual([{ id: "customfield_10010", label: "인수 조건" }]);
  });
});
