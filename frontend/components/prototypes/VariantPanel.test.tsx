import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { VariantPanel } from "./VariantPanel";
import * as api from "@/lib/api/variants";

const ROW = (id: string, form: api.VariantRow["form"], done: number): api.VariantRow => ({
  id, form, memo: "", build_sessions: 1,
  tokens: { requests: 1, input: 1000, output: 200, cache_read: 0, cache_write: 0 },
  demo: { sessions: 1, participants: 2, done, stuck: 1, skipped: 0 },
  survey_responses: 0, preview: { conversations: 2, turns: 5, skill_turns: 4, record_writes: 1 },
});
const NONE: api.VariantComparison = { base: "returns", max: 3, rows: [], base_form: "app",
  adopted: null, adopted_reason: "", adopted_at: null };
const TWO: api.VariantComparison = { ...NONE,
  rows: [ROW("returns", "app", 1), ROW("returns~2", "ai-tool", 3)] };

beforeEach(() => { vi.restoreAllMocks(); });

describe("VariantPanel", () => {
  it("adds a variant in a form the base does not have", async () => {
    vi.spyOn(api, "getVariants").mockResolvedValueOnce(NONE).mockResolvedValue(TWO);
    const create = vi.spyOn(api, "createVariant").mockResolvedValue({ ...TWO, id: "returns~2" });
    const onChanged = vi.fn();
    render(<VariantPanel projectId="p" slug="returns" onChanged={onChanged} />);
    fireEvent.click(await screen.findByRole("button", { name: "다른 형태로도 빌드해 보기" }));
    expect(screen.getByLabelText("앱")).toBeDisabled();
    fireEvent.click(screen.getByLabelText("개인 AI 도구"));
    fireEvent.change(screen.getByLabelText(/무엇을 확인하려는지/), { target: { value: "대화로 충분한지" } });
    fireEvent.click(screen.getByRole("button", { name: "변형 만들기" }));
    await waitFor(() => expect(onChanged).toHaveBeenCalled());
    expect(create).toHaveBeenCalledWith("p", "returns", expect.objectContaining({ form: "ai-tool", memo: "대화로 충분한지" }));
    expect(await screen.findByTestId("variant-table")).toBeInTheDocument();
  });

  it("shows counts side by side and adopts with a reason", async () => {
    vi.spyOn(api, "getVariants").mockResolvedValue(TWO);
    const adopt = vi.spyOn(api, "adoptVariant").mockResolvedValue({ ...TWO, adopted: "returns~2" });
    render(<VariantPanel projectId="p" slug="returns" />);
    const table = await screen.findByTestId("variant-table");
    expect(table.textContent).toContain("3/1/0");
    expect(table.textContent).toContain("1,200");
    fireEvent.click(screen.getAllByRole("button", { name: "채택" })[1]);
    const confirm = screen.getByRole("button", { name: "returns~2 채택" });
    expect(confirm).toBeDisabled();
    fireEvent.change(screen.getByLabelText(/채택 이유/), { target: { value: "대화로 충분했다" } });
    fireEvent.click(confirm);
    await waitFor(() => expect(adopt).toHaveBeenCalledWith("p", "returns", "returns~2", "대화로 충분했다"));
  });

  it("offers nothing to change for viewers and hides the add button at the limit", async () => {
    vi.spyOn(api, "getVariants").mockResolvedValue({ ...TWO,
      rows: [...TWO.rows, ROW("returns~3", "pipeline", 0)] });
    render(<VariantPanel projectId="p" slug="returns" readOnly />);
    await screen.findByTestId("variant-table");
    expect(screen.queryByRole("button", { name: "채택" })).toBeNull();
    expect(screen.queryByRole("button", { name: "다른 형태로도 빌드해 보기" })).toBeNull();
  });
});

describe("VariantPanel reflect", () => {
  it("uploads the comparison summary and opens a draft that names it", async () => {
    const client = await import("@/lib/api/client");
    vi.spyOn(api, "getVariants").mockResolvedValue({ ...TWO, adopted: "returns~2", adopted_reason: "x" });
    vi.spyOn(api, "getComparisonDoc").mockResolvedValue({
      markdown: "# 형태별 변형 비교\n", name: "variant-comparison.md", adopted: "returns~2",
      base_is_adopted: false });
    const upload = vi.spyOn(client, "uploadFile").mockResolvedValue({
      path: "uploads/ab/variant-comparison.md", original: null, chars: 10, truncated: false });
    render(<VariantPanel projectId="p" slug="returns" />);
    fireEvent.click(await screen.findByRole("button", { name: "비교 결과를 Discovery에 반영" }));
    const link = await screen.findByRole("link", { name: "Discovery에서 요청 초안 열기" });
    expect((upload.mock.calls[0][1] as File).name).toBe("variant-comparison.md");
    const draft = new URL(link.getAttribute("href")!, "http://x").searchParams.get("draft")!;
    expect(draft).toContain("`returns~2`를 채택");
    expect(draft).toContain("채택하지 않은 원본의 것");
    expect(draft).toContain("[첨부 파일: uploads/ab/variant-comparison.md");
  });
});
