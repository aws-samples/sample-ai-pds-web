"""The PM's form decision and the on-request suggestion (proto/solution_form.py)."""
from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from aipds import work_context
from aipds.handoff import ledger, supplement
from aipds.proto import solution_form
from aipds.proto.solution_form import Decision
from aipds.work_context import WorkContext
from fakes.in_memory_s3 import FakeS3Store

SLUG = "prototype"
SPEC = "aiplc-docs/discovery/prototype/prototype-spec.md"
DOC = "aiplc-docs/discovery/discovery-document.md"
PAINS = "aiplc-docs/discovery/envision/pain-point-analysis.md"
NOW = datetime(2026, 1, 5, 9, 0, tzinfo=timezone.utc)


def _reply(**over):
    data = {"scope": {"value": "workflow", "evidence": [
                {"quote": "지난 반품 판정을 다시 본다", "source": "명세 · 사용자 흐름"}]},
            "record_system": {"value": "exists", "evidence": []},
            "candidates": [{"form": "ai-tool-with-system", "why": "주문 메모에 남긴다",
                            "loses": "전용 화면 없음"},
                           {"form": "app", "why": "화면이 필요하면", "loses": ""}]}
    data.update(over)
    return json.dumps(data, ensure_ascii=False)


class Agent:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.prompts: list[str] = []

    async def __call__(self, prompt):
        self.prompts.append(prompt)
        return self.replies.pop(0)


def _decision(form="ai-tool", **kw):
    return Decision(form=form, memo=kw.pop("memo", "조회만 하면 끝나는 일"), **kw)


# ---- decision ----

async def test_no_decision_reads_as_app():
    s3 = FakeS3Store()
    assert await solution_form.load(s3, SLUG) is None
    assert await solution_form.form_of(s3, SLUG) == "app"


async def test_a_decision_is_stored_under_the_prototype():
    s3 = FakeS3Store()
    saved = await solution_form.save(s3, SLUG, _decision(
        record_name="  주문 관리 시스템 ", target_tools=["claude", "claude"]), now=NOW)
    assert saved.decided_at == "2026-01-05T09:00:00Z"
    assert saved.record_name == "주문 관리 시스템" and saved.target_tools == ["claude"]
    assert f"prototypes/{SLUG}/solution-form.json" in s3.blobs
    assert await solution_form.form_of(s3, SLUG) == "ai-tool"


def test_the_reason_is_required():
    with pytest.raises(ValueError):
        Decision(form="app", memo="")
    with pytest.raises(ValueError):
        Decision(form="spreadsheet", memo="x")


async def test_build_history_locks_the_form_but_not_the_details():
    s3 = FakeS3Store()
    await solution_form.save(s3, SLUG, _decision("ai-tool"))
    s3.blobs[f"prototypes/{SLUG}/source/current.json"] = json.dumps({"gen": 1})
    with pytest.raises(solution_form.Locked):
        await solution_form.save(s3, SLUG, _decision("app"))
    edited = await solution_form.save(s3, SLUG, _decision("ai-tool", memo="이유를 고쳤다"))
    assert edited.memo == "이유를 고쳤다"


async def test_an_existing_app_build_can_record_app_but_not_switch():
    s3 = FakeS3Store()
    s3.blobs["aiplc-docs/discovery/prototype/change-history.md"] = "## gen 1"
    with pytest.raises(solution_form.Locked):
        await solution_form.save(s3, SLUG, _decision("ai-tool"))
    assert (await solution_form.save(s3, SLUG, _decision("app"))).form == "app"


# ---- suggestion ----

async def test_suggestion_reads_every_input_and_is_cached():
    s3 = FakeS3Store()
    s3.blobs[SPEC] = "# 명세\n반품 판정 도우미"
    s3.blobs[DOC] = "# PR/FAQ\n주문 메모"
    s3.blobs[PAINS] = "## Pain Point #1 판정 근거가 흩어짐"
    await work_context.save(s3, WorkContext(record_location="주문 관리 시스템",
                                            ai_tools=["none"]))
    agent = Agent(_reply())
    got = await solution_form.suggest(s3, SLUG, agent, project_id="p", language="ko")
    for text in ("반품 판정 도우미", "# PR/FAQ", "Pain Point #1", "주문 관리 시스템"):
        assert text in agent.prompts[0]
    assert got.scope.value == "workflow" and got.scope.evidence[0].source.startswith("명세")
    assert [c.form for c in got.candidates] == ["ai-tool-with-system", "app"]
    assert got.no_target_tool is True
    again = await solution_form.suggest(s3, SLUG, agent, project_id="p", language="ko")
    assert again == got and len(agent.prompts) == 1
    shown, stale = await solution_form.view(s3, SLUG)
    assert shown == got and stale is False
    s3.blobs[SPEC] += "\n바뀐 줄"
    assert (await solution_form.view(s3, SLUG))[1] is True


async def test_suggestion_never_writes_the_decision():
    s3 = FakeS3Store()
    s3.blobs[SPEC] = "# 명세"
    await solution_form.suggest(s3, SLUG, Agent(_reply()), project_id="p", language="ko")
    assert await solution_form.load(s3, SLUG) is None


async def test_no_spec_costs_no_call():
    agent = Agent()
    assert await solution_form.suggest(FakeS3Store(), SLUG, agent, project_id="p",
                                       language="ko") is None
    assert agent.prompts == []


async def test_a_malformed_reply_is_retried_then_raises():
    s3 = FakeS3Store()
    s3.blobs[SPEC] = "# 명세"
    agent = Agent("not json", _reply(candidates=[{"form": "spreadsheet", "why": "x"}]))
    with pytest.raises(ValueError):
        await solution_form.suggest(s3, SLUG, agent, project_id="p", language="ko")
    assert len(agent.prompts) == 2


def test_english_prompt_for_english_projects():
    prompt = solution_form.build_prompt(solution_form.Inputs(spec="# spec"), "en")
    assert "Write every sentence of the output in English" in prompt


# ---- ledger ----

def test_ledger_lists_non_app_forms_only():
    forms = {"a": solution_form.SolutionForm(form="ai-tool-with-system", record_name="문서 위키",
                                             target_tools=["claude"], memo="리뷰 이력을 남긴다",
                                             decided_at="2026-01-05T09:00:00Z"),
             "b": solution_form.SolutionForm(form="app", memo="화면이 본질",
                                             decided_at="2026-01-05T09:00:00Z")}
    text = ledger.build({}, supplement.Supplement(), "ko", forms)
    assert "## 프로토타입 형태 (PM)" in text
    assert "| a | AI 도구 + 기존 시스템" in text and "리뷰 이력을 남긴다" in text
    assert "| b |" not in text


def test_ledger_without_forms_is_unchanged():
    base = ledger.build({}, supplement.Supplement(), "ko")
    only_app = {"b": solution_form.SolutionForm(form="app", memo="x", decided_at="t")}
    assert ledger.build({}, supplement.Supplement(), "ko", only_app) == base
    assert ledger.build({}, supplement.Supplement(), "ko", {}) == base


# ---- no tool connection ----

def test_no_tools_is_only_for_a_personal_ai_tool():
    """Data access is the first thing real work runs into, so dropping the tools is the PM's call for
    the one form whose inputs can all come from the user."""
    assert _decision("ai-tool", no_tools=True).no_tools is True
    for form in ("ai-tool-with-system", "app", "pipeline"):
        with pytest.raises(ValueError):
            _decision(form, no_tools=True)
    assert _decision("ai-tool").no_tools is False


async def test_build_history_locks_no_tools_with_the_form():
    s3 = FakeS3Store()
    await solution_form.save(s3, SLUG, _decision("ai-tool", no_tools=True))
    s3.blobs[f"prototypes/{SLUG}/source/current.json"] = json.dumps({"gen": 1})
    with pytest.raises(solution_form.Locked):
        await solution_form.save(s3, SLUG, _decision("ai-tool"))
    assert (await solution_form.save(s3, SLUG, _decision("ai-tool", no_tools=True, memo="고침"))).no_tools


def test_the_ledger_names_a_form_with_no_tools():
    saved = solution_form.SolutionForm(**_decision("ai-tool", no_tools=True).model_dump(), decided_at="t")
    text = ledger.build({}, supplement.Supplement(), "ko", {SLUG: saved})
    assert "개인 AI 도구 (skill만, 연결할 도구 없음)" in text
