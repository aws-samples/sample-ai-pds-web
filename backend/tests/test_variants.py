"""One spec built in several forms (proto/variants.py, design §9)."""
from __future__ import annotations

import json

import pytest

from aipds.proto import demo_notes, layout, solution_form, variants
from aipds.proto.solution_form import Decision
from aipds.token_usage import UsageRecorder
from fakes.in_memory_s3 import FakeS3Store

BASE = "returns"
SPEC = f"aiplc-docs/discovery/prototypes/{BASE}/PROTOTYPE-{BASE}.md"


def _d(form, memo="비교해 본다"):
    return Decision(form=form, memo=memo)


# ---- layout seam ----

def test_variant_ids_read_their_bases_inputs_and_write_elsewhere():
    v = layout.variant_id(BASE, 2)
    assert v == "returns~2" and layout.is_variant(v) and layout.base_of(v) == BASE
    assert layout.spec_key(v) == SPEC
    assert layout.build_instructions_key(v) == layout.build_instructions_key(BASE)
    assert layout.iteration_log_key(v) == layout.iteration_log_key(BASE)
    assert layout.validation_results_key(v) == layout.validation_results_key(BASE)
    for key in (layout.change_history_key(v), layout.survey_aggregate_key(v),
                demo_notes.notes_key(v)):
        assert key.startswith("prototype-variants/returns~2/docs/")
        assert not key.startswith("aiplc-docs/")


def test_ordinary_ids_are_unchanged():
    for pid in ("prototype", "returns", "a-b-2"):
        assert not layout.is_variant(pid) and layout.base_of(pid) == pid
    assert layout.artifact_dir("prototype") == "aiplc-docs/discovery/prototype"
    assert layout.change_history_key(BASE) == f"aiplc-docs/discovery/prototypes/{BASE}/change-history.md"


def test_a_spec_cannot_pose_as_a_variant():
    found = layout.discover([SPEC, "aiplc-docs/discovery/prototypes/x~2/PROTOTYPE-x~2.md"])
    assert found == {BASE: SPEC}


# ---- registry ----

async def test_variants_are_limited_and_their_forms_differ():
    s3 = FakeS3Store()
    v2 = await variants.create(s3, BASE, _d("ai-tool"))
    assert v2 == "returns~2"
    assert (await solution_form.load(s3, v2)).form == "ai-tool"
    with pytest.raises(variants.VariantError) as same:
        await variants.create(s3, BASE, _d("ai-tool"))
    assert same.value.code == "variant_same_form"
    with pytest.raises(variants.VariantError) as same_as_base:
        await variants.create(s3, BASE, _d("app"))       # the base, undecided, is an app
    assert same_as_base.value.code == "variant_same_form"
    v3 = await variants.create(s3, BASE, _d("ai-tool-with-system"))
    with pytest.raises(variants.VariantError) as full:
        await variants.create(s3, BASE, _d("pipeline"))
    assert full.value.code == "variant_limit"
    assert (await variants.load(s3, BASE)).members() == [BASE, v2, v3]
    with pytest.raises(variants.VariantError):
        await variants.create(s3, v2, _d("pipeline"))


async def test_only_listed_variants_are_known():
    s3 = FakeS3Store()
    assert await variants.is_known(s3, BASE)
    assert not await variants.is_known(s3, "returns~2")
    await variants.create(s3, BASE, _d("ai-tool"))
    assert await variants.is_known(s3, "returns~2")


async def test_adopting_and_forgetting():
    s3 = FakeS3Store()
    v2 = await variants.create(s3, BASE, _d("ai-tool"))
    reg = await variants.adopt(s3, BASE, v2, "  기록처가  필요 없었다 ")
    assert reg.adopted == v2 and reg.adopted_reason == "기록처가 필요 없었다"
    assert await variants.adopted_of(s3, BASE) == v2
    with pytest.raises(variants.VariantError):
        await variants.adopt(s3, BASE, "returns~3", "x")
    s3.blobs[layout.change_history_key(v2)] = "## gen 1"
    await variants.forget(s3, v2)
    reg = await variants.load(s3, BASE)
    assert reg.members() == [BASE] and reg.adopted is None
    assert layout.change_history_key(v2) not in s3.blobs
    assert await variants.adopted_of(s3, BASE) == BASE


# ---- comparison ----

async def _seed_demo(s3, slug, outcome):
    await demo_notes.add(s3, slug, demo_notes.DemoRecordIn(
        participants=[{"role": "상담원", "count": 2}],
        tasks=[{"task": "반품 판정 받기", "outcome": outcome}]), language="ko")


async def test_the_comparison_lays_out_counts_without_a_verdict():
    s3 = FakeS3Store()
    s3.blobs[SPEC] = "# spec"
    v2 = await variants.create(s3, BASE, _d("ai-tool"))
    s3.blobs[layout.change_history_key(BASE)] = "\n## a · gen 1\n\n## b · gen 2\n"
    s3.blobs[layout.change_history_key(v2)] = "\n## a · gen 1\n"
    await _seed_demo(s3, BASE, "stuck")
    await _seed_demo(s3, v2, "done")
    usage = UsageRecorder(s3, "p", "prototype", key=variants.usage_key(v2))
    usage.add_sdk_usage({"input_tokens": 100, "output_tokens": 20})
    await usage.flush()
    s3.blobs[f"demo-records/{v2}/preview-conversations/{'a' * 32}.jsonl"] = json.dumps({
        "at": "t", "summary": {"skills": ["return-check"], "toolCalls": 2, "recordWrites": 1}}) + "\n"
    data = await variants.comparison(s3, BASE)
    rows = {r["id"]: r for r in data["rows"]}
    assert rows[BASE]["form"] == "app" and rows[BASE]["build_sessions"] == 2
    assert rows[BASE]["demo"]["stuck"] == 1
    assert rows[v2]["build_sessions"] == 1 and rows[v2]["demo"]["done"] == 1
    assert rows[v2]["tokens"]["input"] == 100 and rows[v2]["tokens"]["output"] == 20
    assert rows[v2]["preview"] == {"conversations": 1, "turns": 1, "skill_turns": 1,
                                   "record_writes": 1}
    assert "verdict" not in json.dumps(data)


async def test_the_markdown_carries_the_adopted_variants_evidence_only():
    s3 = FakeS3Store()
    s3.blobs[SPEC] = "# spec"
    v2 = await variants.create(s3, BASE, _d("ai-tool"))
    await _seed_demo(s3, BASE, "stuck")
    await _seed_demo(s3, v2, "done")
    s3.blobs[layout.change_history_key(v2)] = "\n## 2026-01-05 · gen 1\n\n**변경**\n실행 형태: skill\n"
    md = await variants.comparison_markdown(s3, BASE, "ko")
    assert "아직 채택한 변형이 없습니다" in md and "## 채택한 변형의 근거" not in md
    await variants.adopt(s3, BASE, v2, "대화로 충분했다")
    md = await variants.comparison_markdown(s3, BASE, "ko")
    assert "`returns~2` (개인 AI 도구) — 대화로 충분했다" in md
    assert "| `returns~2` (채택) | 개인 AI 도구 |" in md
    assert "## 채택한 변형의 근거" in md and "실행 형태: skill" in md
    assert "#### 2026-01-05 · gen 1" in md                 # headings demoted under the section
    assert "검증 결론(Step 6)의 근거로 쓰지 마세요" in md
    await variants.adopt(s3, BASE, BASE, "화면이 필요했다")
    assert "## 채택한 변형의 근거" not in await variants.comparison_markdown(s3, BASE, "ko")
    assert "Adopted variant" in await variants.comparison_markdown(s3, BASE, "en")


async def test_a_variant_session_builds_from_the_base_spec(tmp_path):
    from aipds.proto.limits import BuildSemaphore
    from aipds.proto.session import PrototypeSession

    class Builder:
        def set_form(self, form):
            self.form = form

    s3 = FakeS3Store()
    s3.blobs[SPEC] = "# 반품 명세"
    v2 = await variants.create(s3, BASE, _d("ai-tool"))
    builder = Builder()
    session = PrototypeSession(project_id="p", slug=v2, s3=s3, build_root=tmp_path,
                               builder_factory=lambda sid, resume: builder,
                               semaphore=BuildSemaphore(max_concurrent=1))
    await session.start()
    assert builder.form == "ai-tool"
    assert (tmp_path / "p" / v2 / SPEC).read_text(encoding="utf-8") == "# 반품 명세"
    assert SPEC in session.first_prompt()
