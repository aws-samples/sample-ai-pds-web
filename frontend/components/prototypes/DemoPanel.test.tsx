import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { DemoPanel } from "./DemoPanel";
import * as api from "@/lib/api/demoRecords";

const PID = "p1";
const SLUG = "prototype";
const PATH = "aiplc-docs/discovery/prototype/demo-notes.md";
const RECORD: api.DemoRecord = {
  id: "20260105T043000Z-abc123", at: "2026-01-05T04:30:00Z", gen: 2,
  participants: [{ role: "현장 관리자", count: 3 }],
  tasks: [{ task: "오늘 할 일 찾기", outcome: "stuck", note: "메뉴를 못 찾음" }],
  notes: "",
};

const SUGGESTION: api.DemoTaskSuggestion = {
  key: "k1", at: "2026-01-05T04:00:00Z", gen: 2,
  hypothesis: "연락 대상 찾는 시간이 절반으로 준다",
  tasks: [{ task: "오늘 연락할 고객 찾기", validates: "PP#1" },
          { task: "연락 결과 남기기", validates: "PP#2" }],
};
const FRESH: api.DemoTasksView = { suggestion: SUGGESTION, stale: false, building: false };

beforeEach(() => {
  vi.restoreAllMocks();
  vi.spyOn(api, "getDemoTasks").mockResolvedValue(FRESH);
});

describe("DemoPanel", () => {
  it("saves a demo with roles and tasks and tells the reflect box", async () => {
    vi.spyOn(api, "listDemoRecords")
      .mockResolvedValueOnce({ records: [], path: null })
      .mockResolvedValue({ records: [RECORD], path: PATH });
    const add = vi.spyOn(api, "addDemoRecord").mockResolvedValue({ record: RECORD, path: PATH });
    const onChanged = vi.fn();
    render(<DemoPanel projectId={PID} slug={SLUG} onChanged={onChanged} />);

    const save = await screen.findByRole("button", { name: "시연 기록 저장" });
    // Nothing to save until a participant role is given.
    expect(save).toBeDisabled();
    await userEvent.type(screen.getByRole("textbox", { name: "역할" }), "현장 관리자");
    await userEvent.clear(screen.getByRole("spinbutton", { name: "인원" }));
    await userEvent.type(screen.getByRole("spinbutton", { name: "인원" }), "3");
    await userEvent.type(screen.getByRole("textbox", { name: "과업" }), "오늘 할 일 찾기");
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "결과" }), "stuck");
    await userEvent.click(save);

    expect(add).toHaveBeenCalledWith(PID, SLUG, {
      participants: [{ role: "현장 관리자", count: 3 }],
      tasks: [{ task: "오늘 할 일 찾기", outcome: "stuck", note: "" }],
      notes: "",
    });
    const list = await screen.findByRole("list", { name: "저장된 시연 기록" });
    expect(list).toHaveTextContent("gen 2");
    expect(list).toHaveTextContent("오늘 할 일 찾기: 막힘");
    expect(onChanged).toHaveBeenCalled();
    // The request to Discovery lives in ReflectPanel, which can name the survey too.
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  });

  it("lets a record be deleted", async () => {
    vi.spyOn(api, "listDemoRecords")
      .mockResolvedValueOnce({ records: [RECORD], path: PATH })
      .mockResolvedValue({ records: [], path: null });
    const del = vi.spyOn(api, "deleteDemoRecord").mockResolvedValue();
    render(<DemoPanel projectId={PID} slug={SLUG} />);
    await userEvent.click(await screen.findByRole("button", { name: "이 시연 기록 삭제" }));
    expect(del).toHaveBeenCalledWith(PID, SLUG, RECORD.id);
    await waitFor(() =>
      expect(screen.queryByRole("list", { name: "저장된 시연 기록" })).not.toBeInTheDocument());
  });

  it("is read-only for viewers", async () => {
    vi.spyOn(api, "listDemoRecords").mockResolvedValue({ records: [RECORD], path: PATH });
    render(<DemoPanel projectId={PID} slug={SLUG} readOnly />);
    expect(await screen.findByRole("list", { name: "저장된 시연 기록" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "시연 기록 저장" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "이 시연 기록 삭제" })).not.toBeInTheDocument();
  });

  it("adds a ticked suggestion as a row that keeps what it validates", async () => {
    vi.spyOn(api, "listDemoRecords").mockResolvedValue({ records: [], path: null });
    const add = vi.spyOn(api, "addDemoRecord").mockResolvedValue({ record: RECORD, path: PATH });
    render(<DemoPanel projectId={PID} slug={SLUG} />);

    expect(await screen.findByText(/연락 대상 찾는 시간이 절반으로 준다/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("checkbox", { name: /오늘 연락할 고객 찾기/ }));
    // The blank starter row gives way to the added one.
    const rows = screen.getAllByRole("textbox", { name: "과업" });
    expect(rows.map((r) => (r as HTMLInputElement).value)).toEqual(["오늘 연락할 고객 찾기"]);

    await userEvent.type(screen.getByRole("textbox", { name: "역할" }), "상담원");
    const save = screen.getByRole("button", { name: "시연 기록 저장" });
    // The outcome starts unpicked: a default would be saved unchecked and read as evidence.
    expect(save).toBeDisabled();
    expect(screen.getByText("결과를 고르지 않은 과업이 있습니다.")).toBeInTheDocument();
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "결과" }), "stuck");
    await userEvent.click(save);
    expect(add).toHaveBeenCalledWith(PID, SLUG, {
      participants: [{ role: "상담원", count: 1 }],
      tasks: [{ task: "오늘 연락할 고객 찾기", outcome: "stuck", note: "", validates: "PP#1" }],
      notes: "",
    });
  });

  it("unticking removes the row, and add-all adds the rest once", async () => {
    vi.spyOn(api, "listDemoRecords").mockResolvedValue({ records: [], path: null });
    render(<DemoPanel projectId={PID} slug={SLUG} />);
    const first = await screen.findByRole("checkbox", { name: /오늘 연락할 고객 찾기/ });
    await userEvent.click(first);
    await userEvent.click(first);
    expect(screen.getAllByRole("textbox", { name: "과업" }).map((r) => (r as HTMLInputElement).value))
      .toEqual([""]);
    await userEvent.click(screen.getByRole("button", { name: "모두 추가" }));
    expect(screen.getAllByRole("textbox", { name: "과업" })).toHaveLength(2);
    expect(screen.getByRole("button", { name: "모두 추가" })).toBeDisabled();
  });

  it("generates only when asked, never on open", async () => {
    vi.spyOn(api, "listDemoRecords").mockResolvedValue({ records: [], path: null });
    vi.spyOn(api, "getDemoTasks").mockResolvedValue({ suggestion: null, stale: false, building: false });
    const gen = vi.spyOn(api, "suggestDemoTasks").mockResolvedValue(FRESH);
    render(<DemoPanel projectId={PID} slug={SLUG} />);
    const button = await screen.findByRole("button", { name: "과업 제안받기" });
    expect(gen).not.toHaveBeenCalled();
    await userEvent.click(button);
    expect(gen).toHaveBeenCalledWith(PID, SLUG, false);
    expect(await screen.findByRole("checkbox", { name: /연락 결과 남기기/ })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "과업 제안받기" })).not.toBeInTheDocument();
  });

  it("cannot be asked for while a build is running", async () => {
    vi.spyOn(api, "listDemoRecords").mockResolvedValue({ records: [], path: null });
    vi.spyOn(api, "getDemoTasks").mockResolvedValue({ suggestion: null, stale: false, building: true });
    const gen = vi.spyOn(api, "suggestDemoTasks");
    render(<DemoPanel projectId={PID} slug={SLUG} />);
    expect(await screen.findByText(/빌드가 끝나면 과업을 제안받을 수 있습니다/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "과업 제안받기" })).toBeDisabled();
    expect(gen).not.toHaveBeenCalled();
  });

  it("keeps a stale list and only offers a new one", async () => {
    vi.spyOn(api, "listDemoRecords").mockResolvedValue({ records: [], path: null });
    vi.spyOn(api, "getDemoTasks").mockResolvedValue({ ...FRESH, stale: true });
    const gen = vi.spyOn(api, "suggestDemoTasks").mockResolvedValue({
      suggestion: { ...SUGGESTION, key: "k2", tasks: [{ task: "새 과업", validates: "" }] },
      stale: false, building: false,
    });
    render(<DemoPanel projectId={PID} slug={SLUG} />);
    expect(await screen.findByText(/빌드나 명세가 바뀌었습니다/)).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: /오늘 연락할 고객 찾기/ })).toBeInTheDocument();
    expect(gen).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "다시 제안" }));
    expect(gen).toHaveBeenCalledWith(PID, SLUG, false);
    expect(await screen.findByRole("checkbox", { name: /새 과업/ })).toBeInTheDocument();
  });

  it("does not look up or generate suggestions for viewers", async () => {
    vi.spyOn(api, "listDemoRecords").mockResolvedValue({ records: [], path: null });
    const look = vi.spyOn(api, "getDemoTasks");
    render(<DemoPanel projectId={PID} slug={SLUG} readOnly />);
    await waitFor(() => expect(api.listDemoRecords).toHaveBeenCalled());
    expect(look).not.toHaveBeenCalled();
  });
});
