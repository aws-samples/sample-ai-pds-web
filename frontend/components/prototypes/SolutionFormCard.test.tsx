import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { SolutionFormCard } from "./SolutionFormCard";
import type { SolutionFormView } from "@/lib/api/solutionForm";

const api = vi.hoisted(() => ({
  getSolutionForm: vi.fn(),
  suggestSolutionForm: vi.fn(),
  saveSolutionForm: vi.fn(),
}));
vi.mock("@/lib/api/solutionForm", async (orig) => ({
  ...(await orig<typeof import("@/lib/api/solutionForm")>()),
  ...api,
}));

const EMPTY: SolutionFormView = { decision: null, suggestion: null, stale: false, locked: false, building: false };
const SUGGESTED: SolutionFormView = {
  ...EMPTY,
  suggestion: {
    key: "k", at: "t", no_target_tool: false,
    scope: { value: "workflow", evidence: [{ quote: "지난 판정을 다시 본다", source: "명세" }] },
    record_system: { value: "exists", evidence: [] },
    candidates: [{ form: "ai-tool-with-system", why: "주문 메모에 남긴다", loses: "전용 화면 없음" }],
  },
};

describe("SolutionFormCard", () => {
  beforeEach(() => {
    api.getSolutionForm.mockResolvedValue(EMPTY);
    api.suggestSolutionForm.mockResolvedValue(SUGGESTED);
    api.saveSolutionForm.mockImplementation(async (_p, _s, body) => ({
      ...EMPTY, decision: { ...body, decided_at: "t" } }));
  });

  it("asks for a suggestion only on request and preselects nothing", async () => {
    render(<SolutionFormCard projectId="p" slug="s" built={false} />);
    await screen.findByText("결과물 형태 정하기");
    expect(api.suggestSolutionForm).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "형태 후보 받기" }));
    await screen.findByTestId("form-suggestion");
    expect(screen.getByText(/주문 메모에 남긴다/)).toBeInTheDocument();
    for (const radio of screen.getAllByRole("radio")) expect(radio).not.toBeChecked();
    expect(screen.getByRole("button", { name: "형태 저장" })).toBeDisabled();
  });

  it("needs a form and a reason to save", async () => {
    render(<SolutionFormCard projectId="p" slug="s" built={false} />);
    await screen.findByText("결과물 형태 정하기");
    fireEvent.click(screen.getByLabelText(/개인 AI 도구/));
    expect(screen.getByRole("button", { name: "형태 저장" })).toBeDisabled();
    fireEvent.change(screen.getByLabelText(/PM이 정한 이유/), { target: { value: "조회만 하면 끝" } });
    fireEvent.click(screen.getByRole("button", { name: "형태 저장" }));
    await screen.findByTestId("form-summary");
    expect(api.saveSolutionForm).toHaveBeenCalledWith("p", "s", expect.objectContaining({
      form: "ai-tool", memo: "조회만 하면 끝" }));
  });

  it("a built prototype without a decision reads as an app", async () => {
    render(<SolutionFormCard projectId="p" slug="s" built />);
    await screen.findByText(/정하지 않음/);
    expect(screen.queryByText("결과물 형태 정하기")).toBeNull();
  });

  it("says a locked form needs a reset", async () => {
    api.getSolutionForm.mockResolvedValue({ ...EMPTY, locked: true, decision: {
      form: "ai-tool", scope: null, record_system: null, record_name: "", target_tools: [],
      memo: "m", decided_at: "t" } });
    render(<SolutionFormCard projectId="p" slug="s" built />);
    await screen.findByText(/리셋해야 합니다/);
    fireEvent.click(screen.getByRole("button", { name: "고치기" }));
    await waitFor(() => expect(screen.getByLabelText(/^앱/)).toBeDisabled());
  });
});
