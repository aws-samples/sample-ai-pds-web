import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { WorkContextModal } from "./WorkContextModal";

const api = vi.hoisted(() => ({
  getWorkContext: vi.fn(),
  saveWorkContext: vi.fn(),
}));
vi.mock("@/lib/api/workContext", async (orig) => ({
  ...(await orig<typeof import("@/lib/api/workContext")>()),
  ...api,
}));

describe("WorkContextModal", () => {
  beforeEach(() => {
    api.getWorkContext.mockResolvedValue({ context: null, markdown: null, upload_name: "work-context.md" });
    api.saveWorkContext.mockImplementation(async (_pid, body) => ({
      context: body, markdown: `# 업무 맥락\n${body.record_location}\n`, upload_name: "work-context.md",
    }));
  });

  it("saves without attaching anything", async () => {
    const onAttach = vi.fn();
    render(<WorkContextModal projectId="p" onClose={vi.fn()} onAttach={onAttach} />);
    const box = await screen.findByLabelText(/이력과 상태/);
    await waitFor(() => expect(box).not.toBeDisabled());
    fireEvent.change(box, { target: { value: "문서 위키" } });
    fireEvent.click(screen.getByLabelText("Claude"));
    fireEvent.click(screen.getByRole("button", { name: "저장" }));
    await screen.findByText("저장했습니다.");
    expect(api.saveWorkContext).toHaveBeenCalledWith("p", expect.objectContaining({
      record_location: "문서 위키", ai_tools: ["claude"] }));
    expect(onAttach).not.toHaveBeenCalled();
  });

  it("puts the saved context into Discovery as a Markdown attachment", async () => {
    const onAttach = vi.fn().mockResolvedValue(null);
    render(<WorkContextModal projectId="p" onClose={vi.fn()} onAttach={onAttach} />);
    const box = await screen.findByLabelText(/이력과 상태/);
    await waitFor(() => expect(box).not.toBeDisabled());
    fireEvent.change(box, { target: { value: "개인 엑셀" } });
    fireEvent.click(screen.getByRole("button", { name: "Discovery에 자료로 넣기" }));
    await screen.findByText(/첨부했습니다/);
    const file = onAttach.mock.calls[0][0] as File;
    expect(file.name).toBe("work-context.md");
    const text = await new Promise<string>((resolve) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result));
      reader.readAsText(file);
    });
    expect(text).toContain("개인 엑셀");
  });

  it("is read-only for viewers", async () => {
    render(<WorkContextModal projectId="p" onClose={vi.fn()} onAttach={vi.fn()} readOnly />);
    expect(await screen.findByLabelText(/이력과 상태/)).toBeDisabled();
    expect(screen.queryByRole("button", { name: "저장" })).toBeNull();
  });
});
