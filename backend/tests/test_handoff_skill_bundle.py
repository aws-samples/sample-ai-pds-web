"""Handoff files for skill-form prototypes (handoff/skill_bundle.py)."""
from __future__ import annotations

from aipds.handoff import skill_bundle

SNAPSHOT = {"server": "mock", "tools": [
    {"name": "get_order", "description": "Look up one order by its number (read only).",
     "inputSchema": {"type": "object", "properties": {
         "orderId": {"type": "string", "description": "Order number"}}, "required": ["orderId"]},
     "annotations": {}},
    {"name": "record_review", "description": "Write a return decision to the order memo (write).",
     "inputSchema": {"type": "object", "properties": {
         "orderId": {"type": "string", "description": "Which order"},
         "location": {"type": "string", "description": "Where it is written"},
         "author": {"type": "string", "description": "Whose name"},
         "criteriaVersion": {"type": "string", "description": "Criteria table version"},
         "decision": {"type": "string", "enum": ["가능", "불가"]}},
         "required": ["orderId", "decision"]}, "annotations": {}},
]}


def test_read_and_write_tools_are_told_apart():
    get, record = SNAPSHOT["tools"]
    assert skill_bundle.is_write(get) is False
    assert skill_bundle.is_write(record) is True
    assert skill_bundle.is_write({"name": "lookup", "annotations": {"readOnlyHint": False}}) is True
    assert skill_bundle.is_write({"name": "save_x", "annotations": {"readOnlyHint": True}}) is False


def test_the_mcp_spec_lists_schemas_and_leaves_connection_blank():
    text = skill_bundle.mcp_spec(SNAPSHOT, None, "ko")
    assert "## `get_order` (읽기)" in text and "## `record_review` (쓰기)" in text
    assert "| `orderId` | string | 예 | Order number |" in text
    assert "가능 / 불가" in text
    assert "| 접속 대상 (시스템·엔드포인트) |  |" in text
    assert "스냅샷이 없습니다" not in text


def test_without_a_snapshot_names_come_from_tools_ts():
    ts = 'server.registerTool(\n  "find_case", {...});\nserver.registerTool("close_case", {})'
    text = skill_bundle.mcp_spec(None, ts, "en")
    assert "## `find_case` (read)" in text and "## `close_case` (write)" in text
    assert "never ran" in text


def test_record_rules_come_from_the_write_tools_inputs():
    text = skill_bundle.record_rules(SNAPSHOT, "주문 관리 시스템 · 메모", "ko")
    assert "`주문 관리 시스템 · 메모`" in text
    assert "- **어디에**: `location` — Where it is written" in text
    assert "- **누구 이름으로**: `author` — Whose name" in text
    assert "- **어떤 기준 버전으로**: `criteriaVersion` — Criteria table version" in text
    assert "- **무엇을**: `orderId` — Which order; `decision`" in text
    assert "get_order" not in text


def test_record_rules_say_what_is_missing():
    tool = {"name": "add_note", "inputSchema": {"properties": {"text": {"type": "string"}}}}
    text = skill_bundle.record_rules({"tools": [tool]}, "", "en")
    assert "- **Where**: (not in the input — to be decided)" in text


def test_fidelity_has_the_fixed_lines_and_one_per_target_tool():
    text = skill_bundle.fidelity(["claude", "chatgpt"], "ko")
    assert "skill 안의 스크립트는 실행되지 않았습니다" in text
    assert "같은 하네스라" in text and "ChatGPT: skill을 읽는 방식이 달라 근사치" in text
    assert "Kiro" not in text
    assert "대상 AI 도구를 정하지 않았습니다" in skill_bundle.fidelity([], "ko")


def test_one_bundle_sits_at_the_root_and_several_get_a_folder_each():
    assert skill_bundle.folders({}) == []
    assert skill_bundle.folders({"a": None}) == [""]
    assert skill_bundle.folders({"a": None, "b": None}) == ["a/", "b/"]


def test_the_claude_line_does_not_say_to_ship_the_skills_as_is():
    """Upstream, a prototype is not production code; the project rules route the skills through Requirements Analysis."""
    for language in ("ko", "en"):
        text = skill_bundle.fidelity(["claude"], language)
        assert "그대로 넣고" not in text and "Put the skill folder in as is" not in text


def test_fidelity_without_tools_and_with_judged_calls():
    from aipds.proto.demo_notes import SkillCallTally
    text = skill_bundle.fidelity([], "ko", tools=False)
    assert "연결할 도구 없이 검증하기로 했습니다" in text and "mcp__mock__" not in text
    assert "과업별 skill 호출을 판정하지 않았습니다" in text
    calls = SkillCallTally(judged=3, right=2, wrong=(("날씨 묻기", "불리지 않아야 함", "return-check"),),
                           unjudged=1)
    text = skill_bundle.fidelity(["claude"], "ko", calls=calls)
    assert "판정한 과업 3개 중 2개에서 호출이 맞았습니다" in text
    assert "- 날씨 묻기 — 기대 불리지 않아야 함 → 실제 return-check" in text
    assert "판정하지 않은 과업이 1개" in text
