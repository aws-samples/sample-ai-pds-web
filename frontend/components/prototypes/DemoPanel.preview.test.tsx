import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { DemoPanel } from "./DemoPanel";
import * as api from "@/lib/api/demoRecords";

const RECORD: api.DemoRecord = {
  id: "r1", at: "2026-01-05T04:30:00Z", gen: 1,
  participants: [{ role: "상담원", count: 2 }], tasks: [], notes: "",
};
const CONVERSATION: api.PreviewConversation = {
  id: "c1", first_at: "2026-01-05T04:00:00Z", last_at: "2026-01-05T04:10:00Z",
  first_request: "SM-1001 반품 되나요?", conversations: 1, turns: 3,
  skills: ["return-check"], tool_calls: 4, record_writes: 1,
};

beforeEach(() => {
  vi.restoreAllMocks();
  vi.spyOn(api, "getDemoTasks").mockResolvedValue({ suggestion: null, stale: false, building: false });
  vi.spyOn(api, "listDemoRecords").mockResolvedValue({ records: [], path: null });
});

describe("DemoPanel preview summary", () => {
  it("is not offered for app prototypes", async () => {
    render(<DemoPanel projectId="p" slug="s" />);
    await screen.findByRole("button", { name: "시연 기록 저장" });
    expect(screen.queryByTestId("preview-activity")).toBeNull();
  });

  it("attaches the picked conversations' summary to the record", async () => {
    vi.spyOn(api, "getPreviewActivity").mockResolvedValue({ conversations: [CONVERSATION] });
    const add = vi.spyOn(api, "addDemoRecord").mockResolvedValue({ record: RECORD, path: "x" });
    render(<DemoPanel projectId="p" slug="s" form="ai-tool-with-system" />);
    await userEvent.click(await screen.findByRole("button", { name: "미리보기 대화 불러오기" }));
    await userEvent.click(await screen.findByRole("checkbox"));
    expect(screen.getAllByText(/도구 호출 4회 · 기록처 쓰기 1건/).length).toBeGreaterThan(0);
    await userEvent.type(screen.getByRole("textbox", { name: "역할" }), "상담원");
    await userEvent.click(screen.getByRole("button", { name: "시연 기록 저장" }));
    expect(add).toHaveBeenCalledWith("p", "s", expect.objectContaining({
      preview: { conversations: 1, turns: 3, skills: ["return-check"], tool_calls: 4, record_writes: 1 },
    }));
  });

  it("saves without a preview when none is picked", async () => {
    const add = vi.spyOn(api, "addDemoRecord").mockResolvedValue({ record: RECORD, path: "x" });
    render(<DemoPanel projectId="p" slug="s" form="ai-tool" />);
    await userEvent.type(await screen.findByRole("textbox", { name: "역할" }), "상담원");
    await userEvent.click(screen.getByRole("button", { name: "시연 기록 저장" }));
    expect(add.mock.calls[0][2]).not.toHaveProperty("preview");
  });

  it("lets the recorder check each task's skill call against a linked conversation", async () => {
    vi.spyOn(api, "getDemoTasks").mockResolvedValue({
      suggestion: { key: "k", at: "t", gen: 1, hypothesis: "", tasks: [
        { task: "반품 되는지 판단하기", validates: "", expected_skill: "return-check" }] },
      stale: false, building: false,
      skills: [{ name: "return-check", description: "returns" }],
    });
    vi.spyOn(api, "getPreviewActivity").mockResolvedValue({ conversations: [CONVERSATION] });
    const add = vi.spyOn(api, "addDemoRecord").mockResolvedValue({ record: RECORD, path: "x" });
    render(<DemoPanel projectId="p" slug="s" form="ai-tool" />);
    await userEvent.click(await screen.findByRole("checkbox", { name: /반품 되는지 판단하기/ }));
    expect(screen.getByRole("combobox", { name: "기대 skill" })).toHaveValue("return-check");
    await userEvent.click(screen.getByRole("button", { name: "미리보기 대화 불러오기" }));
    await userEvent.selectOptions(await screen.findByRole("combobox", { name: "대화" }), "c1");
    expect(screen.getByText("실제 호출: return-check")).toBeInTheDocument();
    await userEvent.type(screen.getByRole("textbox", { name: "역할" }), "상담원");
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "결과" }), "done");
    // Linked and expected: the judgment is the recorder's, and it starts unpicked.
    expect(screen.getByRole("button", { name: "시연 기록 저장" })).toBeDisabled();
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "호출 판정" }), "right");
    await userEvent.click(screen.getByRole("button", { name: "시연 기록 저장" }));
    expect(add.mock.calls[0][2].tasks).toEqual([expect.objectContaining({
      task: "반품 되는지 판단하기", expected_skill: "return-check",
      invoked_skills: ["return-check"], skill_call: "right" })]);
  });

  it("keeps an app record free of skill fields", async () => {
    const add = vi.spyOn(api, "addDemoRecord").mockResolvedValue({ record: RECORD, path: "x" });
    render(<DemoPanel projectId="p" slug="s" />);
    await userEvent.type(await screen.findByRole("textbox", { name: "역할" }), "상담원");
    await userEvent.type(screen.getByRole("textbox", { name: "과업" }), "후보 찾기");
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "결과" }), "done");
    expect(screen.queryByTestId("skill-check")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "시연 기록 저장" }));
    expect(add.mock.calls[0][2].tasks[0]).not.toHaveProperty("expected_skill");
  });
});
