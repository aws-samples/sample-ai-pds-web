import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ReflectPanel } from "./ReflectPanel";
import * as api from "@/lib/api/validationEvidence";

const PID = "p1";
const SLUG = "prototype";
const AGG = "aiplc-docs/discovery/prototype/survey-aggregate.md";
const DEMO = "aiplc-docs/discovery/prototype/demo-notes.md";
const NONE: api.ValidationEvidence = { survey: null, survey_pending: false, demo: null, results: null };
const BOTH: api.ValidationEvidence = {
  survey: { path: AGG, responses: 12, open: true },
  survey_pending: false,
  demo: { path: DEMO, sessions: 2, participants: 6 },
  results: null,
};

function draftOf(link: HTMLElement): string {
  return new URL(link.getAttribute("href")!, "http://x").searchParams.get("draft")!;
}

beforeEach(() => vi.restoreAllMocks());

describe("ReflectPanel", () => {
  it("shows nothing when there is no feedback", async () => {
    const get = vi.spyOn(api, "getValidationEvidence").mockResolvedValue(NONE);
    const { container } = render(<ReflectPanel projectId={PID} slug={SLUG} />);
    await vi.waitFor(() => expect(get).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });

  it("sends both files in one request by default, counts kept apart", async () => {
    vi.spyOn(api, "getValidationEvidence").mockResolvedValue(BOTH);
    render(<ReflectPanel projectId={PID} slug={SLUG} />);
    expect(await screen.findByText(/응답 12건/)).toBeInTheDocument();
    expect(screen.getByText(/2회 · 참여자 6명/)).toBeInTheDocument();
    expect(screen.getByText(/응답 수집 중/)).toBeInTheDocument();
    const draft = draftOf(screen.getByRole("link", { name: "Discovery에 반영하기" }));
    expect(draft).toContain(`- 설문 집계: ${AGG} (설문은 아직 응답을 받는 중입니다)`);
    expect(draft).toContain(`- 시연 기록: ${DEMO}`);
    expect(draft).toContain("따로 적어 주세요");
    expect(draft).not.toContain("이번에는 제외");
  });

  it("names a left-out file so its earlier synthesis is kept", async () => {
    vi.spyOn(api, "getValidationEvidence").mockResolvedValue(BOTH);
    render(<ReflectPanel projectId={PID} slug={SLUG} />);
    await userEvent.click(await screen.findByRole("checkbox", { name: /설문 집계/ }));
    const draft = draftOf(screen.getByRole("link", { name: "Discovery에 반영하기" }));
    expect(draft).not.toContain("- 설문 집계:");
    expect(draft).toContain(`- 시연 기록: ${DEMO}`);
    expect(draft).toContain(`이번에는 제외: ${AGG}`);
    expect(draft).not.toContain("따로 적어 주세요");
  });

  it("cannot send with nothing picked", async () => {
    vi.spyOn(api, "getValidationEvidence").mockResolvedValue(BOTH);
    render(<ReflectPanel projectId={PID} slug={SLUG} />);
    await userEvent.click(await screen.findByRole("checkbox", { name: /설문 집계/ }));
    await userEvent.click(screen.getByRole("checkbox", { name: /시연 기록/ }));
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  });

  it("has no checkbox when there is a single source", async () => {
    vi.spyOn(api, "getValidationEvidence").mockResolvedValue({ ...NONE, demo: BOTH.demo });
    render(<ReflectPanel projectId={PID} slug={SLUG} />);
    const link = await screen.findByRole("link", { name: "Discovery에 반영하기" });
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
    expect(draftOf(link)).toContain(`- 시연 기록: ${DEMO}`);
  });

  it("says when a survey still needs synthesizing", async () => {
    vi.spyOn(api, "getValidationEvidence").mockResolvedValue({ ...NONE, survey_pending: true });
    render(<ReflectPanel projectId={PID} slug={SLUG} />);
    expect(await screen.findByText(/아직 취합하지 않았습니다/)).toBeInTheDocument();
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  });

  it("re-reads when the version changes", async () => {
    const get = vi.spyOn(api, "getValidationEvidence")
      .mockResolvedValueOnce(NONE).mockResolvedValue(BOTH);
    const { rerender } = render(<ReflectPanel projectId={PID} slug={SLUG} version={0} />);
    await vi.waitFor(() => expect(get).toHaveBeenCalledTimes(1));
    rerender(<ReflectPanel projectId={PID} slug={SLUG} version={1} />);
    expect(await screen.findByText(/응답 12건/)).toBeInTheDocument();
  });
});
