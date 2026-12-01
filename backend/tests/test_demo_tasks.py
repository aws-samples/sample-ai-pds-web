"""Suggested demo tasks (proto/demo_tasks.py)."""
from __future__ import annotations

import asyncio
import json

import pytest

from aipds.proto import demo_tasks
from tests.fakes.in_memory_s3 import FakeS3Store

SLUG = "prototype"   # Path A.1's single id
SPEC = "aiplc-docs/discovery/prototype/prototype-spec.md"
HISTORY = "aiplc-docs/discovery/prototype/change-history.md"
AS_BUILT = "aiplc-docs/discovery/prototype/spec-as-built.md"
PAINS = "aiplc-docs/discovery/envision/pain-point-analysis.md"
CACHE = f"prototypes/{SLUG}/demo-tasks.json"


def _reply(*tasks, hypothesis="가설: 연락 대상 찾는 시간이 절반으로 준다"):
    return json.dumps({"hypothesis": hypothesis,
                       "tasks": [{"task": t, "validates": f"PP#{i + 1}"}
                                 for i, t in enumerate(tasks)]}, ensure_ascii=False)


class Agent:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.prompts: list[str] = []

    async def __call__(self, prompt):
        self.prompts.append(prompt)
        return self.replies.pop(0)


def _seed(s3, spec="# Prototype Specification\n### Features to Build\n| 1 | 후보 목록 |"):
    s3.blobs[SPEC] = spec


async def _suggest(s3, agent, **kw):
    return await demo_tasks.suggest(s3, SLUG, agent, project_id="p", language="ko", **kw)


async def test_the_prompt_carries_every_document_that_exists():
    s3 = FakeS3Store()
    _seed(s3)
    s3.blobs[HISTORY] = "## 2026-01-05 · gen 2\n**변경**\n연락 기록 화면을 뺐다"
    s3.blobs[AS_BUILT] = "# as built"
    s3.blobs[PAINS] = "## Pain Point #1 수작업 조회"
    agent = Agent(_reply("오늘 연락할 고객 찾기"))
    got = await _suggest(s3, agent)
    prompt = agent.prompts[0]
    for text in ("후보 목록", "연락 기록 화면을 뺐다", "# as built", "Pain Point #1"):
        assert text in prompt
    assert got.tasks[0].task == "오늘 연락할 고객 찾기"
    assert got.tasks[0].validates == "PP#1"
    assert got.hypothesis.startswith("가설")


async def test_a_missing_document_leaves_no_empty_section():
    s3 = FakeS3Store()
    _seed(s3)
    agent = Agent(_reply("a"))
    await _suggest(s3, agent)
    for label in demo_tasks._SECTIONS["ko"].values():
        assert label not in agent.prompts[0]


async def test_no_spec_is_none_and_costs_no_call():
    agent = Agent()
    assert await _suggest(FakeS3Store(), agent) is None
    assert agent.prompts == []


async def test_same_documents_reuse_the_suggestion_without_a_call():
    s3 = FakeS3Store()
    _seed(s3)
    first = await _suggest(s3, Agent(_reply("a")))
    agent = Agent()
    assert (await _suggest(s3, agent)).key == first.key
    assert agent.prompts == []
    assert await demo_tasks.view(s3, SLUG) == (first, False)


async def test_a_new_history_entry_marks_it_stale_but_keeps_showing_it():
    """Stale never swaps the list under someone mid-demo; it only offers a new one."""
    s3 = FakeS3Store()
    _seed(s3)
    first = await _suggest(s3, Agent(_reply("a")))
    s3.blobs[HISTORY] = "## gen 3\n**변경**\n버튼 색"
    assert await demo_tasks.view(s3, SLUG) == (first, True)


async def test_a_new_generation_alone_does_not_make_it_stale():
    """Generations are cut on every source change inside a session."""
    s3 = FakeS3Store()
    _seed(s3)
    s3.blobs[f"prototypes/{SLUG}/source/current.json"] = json.dumps({"gen": 1})
    first = await _suggest(s3, Agent(_reply("a")))
    assert first.gen == 1
    s3.blobs[f"prototypes/{SLUG}/source/current.json"] = json.dumps({"gen": 7})
    assert await demo_tasks.view(s3, SLUG) == (first, False)


async def test_rolling_the_documents_back_finds_the_earlier_list():
    s3 = FakeS3Store()
    _seed(s3)
    old = await _suggest(s3, Agent(_reply("old")))
    s3.blobs[HISTORY] = "## gen 2"
    new = await _suggest(s3, Agent(_reply("new")))
    assert new.tasks[0].task == "new"
    del s3.blobs[HISTORY]
    agent = Agent()
    assert (await _suggest(s3, agent)).tasks[0].task == "old"
    assert agent.prompts == []
    assert await demo_tasks.view(s3, SLUG) == (old, False)


async def test_refresh_regenerates_for_the_same_documents():
    s3 = FakeS3Store()
    _seed(s3)
    await _suggest(s3, Agent(_reply("a")))
    got = await _suggest(s3, Agent(_reply("b")), refresh=True)
    assert got.tasks[0].task == "b"
    cache = json.loads(s3.blobs[CACHE])
    assert len(cache["entries"]) == 1


async def test_only_a_few_entries_are_kept():
    s3 = FakeS3Store()
    _seed(s3)
    for i in range(demo_tasks.MAX_ENTRIES + 2):
        s3.blobs[HISTORY] = f"## gen {i}"
        await _suggest(s3, Agent(_reply(str(i))))
    assert len(json.loads(s3.blobs[CACHE])["entries"]) == demo_tasks.MAX_ENTRIES


async def test_two_callers_at_once_pay_for_one_call():
    s3 = FakeS3Store()
    _seed(s3)
    agent = Agent(_reply("a"))
    a, b = await asyncio.gather(_suggest(s3, agent), _suggest(s3, agent))
    assert a.key == b.key
    assert len(agent.prompts) == 1


async def test_a_malformed_reply_is_retried_then_raises():
    s3 = FakeS3Store()
    _seed(s3)
    got = await _suggest(s3, Agent("not json", "```json\n" + _reply("a") + "\n```"))
    assert got.tasks[0].task == "a"
    s3.blobs[HISTORY] = "## gen 2"
    with pytest.raises(ValueError):
        await _suggest(s3, Agent("{}", json.dumps({"tasks": []})))


def test_parse_drops_bad_items_and_bounds_the_rest():
    reply = json.dumps({"hypothesis": "h", "tasks": [
        {"task": "  두  칸  "}, {"task": "두 칸"}, {"task": ""}, {"nope": 1}, "x",
        {"task": "y" * 300, "validates": "v" * 300},
        *({"task": f"t{i}"} for i in range(20))]})
    hypothesis, tasks = demo_tasks.parse_reply(reply)
    assert hypothesis == "h"
    assert tasks[0].task == "두 칸" and tasks[0].validates == ""
    assert len(tasks[1].task) == 200 and len(tasks[1].validates) == 120
    assert len(tasks) == demo_tasks.MAX_TASKS


def test_the_suggestion_lives_inside_the_tree_a_reset_wipes():
    assert demo_tasks.cache_key(SLUG).startswith(f"prototypes/{SLUG}/")


def test_both_prompts_carry_the_same_constraints():
    """Two copies, like survey/builder.py: a constraint lost from one quietly worsens only
    that language's suggestions."""
    for ko, en in (("지금 빌드에 실제로 있는 기능만", "only from features that exist in the current build"),
                   ("사용자가 이루려는 목표", "the goal the user is trying to reach"),
                   ("Out of Scope", "Out of Scope"),
                   ("validates", "validates"),
                   ("hypothesis", "hypothesis"),
                   ("성능·보안", "performance, security")):
        assert ko in demo_tasks.PROMPT_KO
        assert en in demo_tasks.PROMPT_EN


# ---- expected skills (skill forms) ----

CATALOG = [{"name": "return-check", "description": "Use when asked whether an order can be returned"}]


def _decide(s3, form, **kw):
    s3.blobs[f"prototypes/{SLUG}/solution-form.json"] = json.dumps(
        {"form": form, "memo": "m", "decided_at": "t", **kw})


async def test_a_skill_form_gets_an_expected_skill_per_task_and_an_off_scope_task():
    s3 = FakeS3Store()
    _seed(s3)
    _decide(s3, "ai-tool")
    reply = json.dumps({"hypothesis": "h", "tasks": [
        {"task": "이 주문이 반품되는지 판단하기", "validates": "", "expected_skill": "return-check"},
        {"task": "오늘 날씨 묻기", "validates": "", "expected_skill": ""},
        {"task": "교환 신청하기", "validates": "", "expected_skill": "made-up-skill"},
    ]}, ensure_ascii=False)
    agent = Agent(reply)
    got = await _suggest(s3, agent, skills=CATALOG)
    assert "- return-check: Use when asked whether an order can be returned" in agent.prompts[0]
    assert "skill이 맡지 않는 요청 과업을 하나 넣고" in agent.prompts[0]
    # A name the model made up is not kept as an expectation.
    assert [t.expected_skill for t in got.tasks] == ["return-check", "", None]


async def test_an_app_prompt_and_tasks_carry_no_skills():
    s3 = FakeS3Store()
    _seed(s3)
    agent = Agent(json.dumps({"hypothesis": "h", "tasks": [
        {"task": "후보 찾기", "validates": "", "expected_skill": "return-check"}]}))
    got = await _suggest(s3, agent, skills=CATALOG)
    assert "expected_skill" not in agent.prompts[0]
    assert got.tasks[0].expected_skill is None


async def test_no_tools_changes_the_form_text_and_the_key():
    s3 = FakeS3Store()
    _seed(s3)
    _decide(s3, "ai-tool")
    with_tools = await demo_tasks.gather(s3, SLUG)
    _decide(s3, "ai-tool", no_tools=True)
    without = await demo_tasks.gather(s3, SLUG)
    assert with_tools.key() != without.key()
    prompt = demo_tasks.build_prompt(without, "ko")
    assert "연결할 도구 없음" in prompt and "모의 MCP" not in prompt
