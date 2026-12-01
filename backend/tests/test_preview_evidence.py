"""Validation wiring for skill-form previews: demo record summaries and demo task inputs."""
from __future__ import annotations

import json

from aipds.proto import demo_notes, demo_tasks, skill_runtime
from aipds.proto.demo_notes import DemoRecordIn, PreviewSummary
from fakes.in_memory_s3 import FakeS3Store

SLUG = "prototype"
SPEC = "aiplc-docs/discovery/prototype/prototype-spec.md"


def _record(**kw):
    return DemoRecordIn(participants=[{"role": "상담원", "count": 2}],
                        tasks=[{"task": "반품 판정 받기", "outcome": "done"}], **kw)


async def test_a_record_without_a_preview_renders_as_before():
    s3 = FakeS3Store()
    await demo_notes.add(s3, SLUG, _record(), language="ko")
    text = s3.blobs[demo_notes.notes_key(SLUG)]
    assert "미리보기 실행 과정" not in text


async def test_a_preview_summary_is_rendered_in_the_notes():
    s3 = FakeS3Store()
    preview = PreviewSummary(conversations=2, turns=5, skills=["return-check"],
                             tool_calls=7, record_writes=3)
    await demo_notes.add(s3, SLUG, _record(preview=preview), language="ko")
    text = s3.blobs[demo_notes.notes_key(SLUG)]
    assert ("- **미리보기 실행 과정**: 대화 2개 · 턴 5회 · 불린 skill return-check · "
            "도구 호출 7회 · 기록처 쓰기 3건") in text
    loaded = await demo_notes.load(s3, SLUG)
    assert loaded[0].preview == preview


async def test_archived_conversations_are_not_read_as_demo_records():
    s3 = FakeS3Store()
    await demo_notes.add(s3, SLUG, _record(), language="ko")
    s3.blobs[f"{skill_runtime.archive_prefix(SLUG)}{'a' * 32}.jsonl"] = "{}\n"
    assert len(await demo_notes.load(s3, SLUG)) == 1


def test_summaries_add_up_turns_per_conversation():
    turns = [
        {"conversation": "a", "at": "1", "user": "q1",
         "summary": {"skills": ["s1"], "toolCalls": 2, "recordWrites": 1}},
        {"conversation": "a", "at": "2", "user": "q2",
         "summary": {"skills": ["s1", "s2"], "toolCalls": 1, "recordWrites": 0}},
        {"conversation": "b", "at": "3", "user": "q3", "summary": {"skills": [], "toolCalls": 0}},
    ]
    total = skill_runtime.summarize(turns)
    assert total == {"conversations": 2, "turns": 3, "tool_calls": 3, "record_writes": 1,
                     "skills": ["s1", "s2"]}
    rows = skill_runtime.conversations_view(turns)
    assert [r["id"] for r in rows] == ["b", "a"]
    assert rows[1]["turns"] == 2 and rows[1]["first_request"] == "q1"
    PreviewSummary(**{k: total[k] for k in PreviewSummary.model_fields})


# ---- demo task suggestions ----

async def test_no_decision_keeps_the_prompt_and_the_cache_key():
    s3 = FakeS3Store()
    s3.blobs[SPEC] = "# spec"
    docs = await demo_tasks.gather(s3, SLUG)
    assert docs.form == "app"
    assert docs.key() == demo_tasks.Inputs(spec="# spec").key()
    assert "결과물 형태" not in demo_tasks.build_prompt(docs)


async def test_a_system_form_asks_for_a_continuity_task():
    s3 = FakeS3Store()
    s3.blobs[SPEC] = "# spec"
    s3.blobs[f"prototypes/{SLUG}/solution-form.json"] = json.dumps({
        "form": "ai-tool-with-system", "memo": "x", "record_name": "주문 관리 시스템",
        "decided_at": "t"})
    docs = await demo_tasks.gather(s3, SLUG)
    prompt = demo_tasks.build_prompt(docs)
    assert "연속성을 확인하는 과업" in prompt and "주문 관리 시스템" in prompt
    assert docs.key() != demo_tasks.Inputs(spec="# spec").key()
    assert "continuity" in demo_tasks.build_prompt(docs, "en")
