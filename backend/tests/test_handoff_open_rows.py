# backend/tests/test_handoff_open_rows.py — handoff/open_rows: candidates, the model's classification checked, the table and marks
from __future__ import annotations

import json

import pytest

from aipds.handoff import open_rows, supplement
from aipds.handoff.package import _labels, lint
from aipds.handoff.readiness import assess
from test_handoff_readiness import A1, D


@pytest.fixture(autouse=True)
def _no_always_asked(monkeypatch):
    """The tests here are about other things; the question asked whatever the material holds (supplement.ALWAYS_ASKED) is
    checked on its own, with `always_asked`."""
    monkeypatch.setattr(supplement, "ALWAYS_ASKED", frozenset())


@pytest.fixture
def always_asked(monkeypatch):
    monkeypatch.setattr(supplement, "ALWAYS_ASKED", frozenset({"constraints.nfr"}))


LAB = _labels("ko")
SPEC = D + "prototype/prototype-spec.md"
HANDOFF = "decisions.md · 인계 시 보완(PM)"
LEDGER = ("| 근거 | 질문 | 답 | 누가 정했나 |\n|---|---|---|---|\n"
          "| go-to-market/gtm-questions.md Q12 | 출시 범위는? | 캡처·수동 입력 | AI 제안 그대로 |\n")

_SPEC_TEXT = """# 명세

## 기능
- 보드

## 미해결 질문

1. **정확도 산정 방식**: 보고된 값의 집계 규칙이
   기록에 없습니다.
2. **gen 2·4 표기**: 빌드 기록에 gen 2·4 제목이 없습니다.

## 다음 절
- 무관
"""


def _collect(record=None, material=None, previous=None):
    material = {SPEC: _SPEC_TEXT} if material is None else material
    return open_rows.collect(assess(A1, {}), record or supplement.Supplement(), material, previous, LAB,
                             {}, HANDOFF)


# ---- candidates ----

def test_a_specs_own_open_questions_become_candidates_item_by_item():
    assert open_rows.spec_items(_SPEC_TEXT) == [
        ("미해결 질문", "**정확도 산정 방식**: 보고된 값의 집계 규칙이 기록에 없습니다."),
        ("미해결 질문", "**gen 2·4 표기**: 빌드 기록에 gen 2·4 제목이 없습니다.")]
    candidates, closed = _collect()
    assert [(c.kind, c.source) for c in candidates] == [("spec", "prototype/prototype-spec.md · 미해결 질문")] * 2
    assert candidates[0].text == "정확도 산정 방식: 보고된 값의 집계 규칙이 기록에 없습니다."
    assert closed == []
    # The key is the item, not its position: the same item keeps its key across versions.
    again, _ = _collect(material={SPEC: _SPEC_TEXT.replace("1. **정확도", "0. **정확도")})
    assert again[0].key == candidates[0].key


def test_a_handoff_answer_merges_into_its_row_or_closes_it():
    """The PM's "being checked" stays attached to the row it came from; an answer closes the row before the model sees it."""
    rows = [open_rows.Row(id="O-01", key="quote:a", question="보존 기간은?", who="PM", when="빌드 전", until="—",
                          source="discovery-document.md", quote="보존 기간은 정해야 한다", file="discovery-document.md"),
            open_rows.Row(id="O-02", key="quote:b", question="링크 유효 기간은?", who="PM", when="빌드 전", until="—",
                          source="discovery-document.md", quote="링크 유효 기간은 미정이다", file="discovery-document.md")]
    material = {D + "discovery-document.md": "보존 기간은 정해야 한다. 링크 유효 기간은 미정이다."}
    record = supplement.Supplement(open_answers={
        supplement.open_key("보존 기간은?"): supplement.OpenAnswer(question="보존 기간은?", pending_with="법무팀"),
        supplement.open_key("링크 유효 기간은?"): supplement.OpenAnswer(question="링크 유효 기간은?", text="7일"),
        supplement.open_key("새 질문"): supplement.OpenAnswer(question="새 질문", unknown=True)})
    candidates, closed = _collect(record, material, open_rows.Record(rows=rows))
    assert [(c.key, c.question, c.checking) for c in candidates] == [
        ("quote:a", "보존 기간은?", "확인 중: 법무팀"),
        ("handoff:" + supplement.open_key("새 질문"), "새 질문", "")]
    assert [(c.key, c.reason) for c in closed] == [("quote:b", "answered")]


def test_a_quote_backed_row_comes_back_only_while_its_quote_is_there():
    row = open_rows.Row(id="O-01", key="quote:a", question="보존 기간은?", who="PM", when="빌드 전", until="—",
                        source="discovery-document.md · 조건", quote="보존 기간은 정해야 한다", file="discovery-document.md")
    kept, _ = _collect(material={D + "discovery-document.md": "조건: 보존 기간은\n정해야 한다."},
                       previous=open_rows.Record(rows=[row]))
    assert [(c.kind, c.question) for c in kept] == [("quote", "보존 기간은?")]
    gone, closed = _collect(material={D + "discovery-document.md": "보존 기간은 3년이다."},
                            previous=open_rows.Record(rows=[row]))
    assert gone == [] and [(c.key, c.reason) for c in closed] == [("quote:a", "source_changed")]


def test_missing_topics_and_a_lagging_spec_are_candidates():
    paths = [D + "prototypes/a/PROTOTYPE-a.md", D + "prototypes/a/change-history.md"]
    state = assess(paths, {D + "prototypes/a/change-history.md": "## 2026-10-12 09:00 UTC · gen 1\n\n최초 빌드\n\n## 2026-10-13 16:27 UTC · gen 2\n\n검색 제거\n"})
    record = supplement.Supplement(answers={"problem.evidence": supplement.Answer(text="인터뷰"),
                                            "problem.why_now": supplement.Answer(unknown=True)})
    candidates, _ = open_rows.collect(state, record, {}, None, LAB, {"problem.why_now": "지금 풀어야 하는 이유"}, HANDOFF)
    kinds = [(c.kind, c.source) for c in candidates]
    assert kinds[0] == ("reconcile", "prototypes/a/change-history.md")
    assert ("topic", HANDOFF) in kinds and ("topic", "재료 없음") in kinds
    assert not any(c.key == "topic:problem.evidence" for c in candidates)


# ---- the model's classification, checked ----

def _candidates():
    spec, other = _collect()[0]
    declared = open_rows.Candidate(key="handoff:x", kind="handoff", text="새 질문", question="새 질문",
                                   source=HANDOFF, checking="")
    return [spec, other, declared]


MATERIAL = {D + "discovery-document.md": "출시 범위: 캡처·수동 입력. 로그인 방식은 아직 정하지 않았다.", SPEC: _SPEC_TEXT,
            "decisions.md": LEDGER}


def test_the_model_places_candidates_and_quoted_additions():
    reply = {"plan": [{"name": "로그인", "holds": "사내 계정 연동"}, {"name": "로그인", "holds": "중복"}],
        "questions": [
        {"id": "O-01", "from": "C1", "question": "정확도는 어떻게 셉니까?", "blocks": "**이번 빌드**", "how": "PM 결정",
         "until": "없음", "impact": "재설계", "source": "prototype/prototype-spec.md · 미해결 질문"},
        {"id": "O-02", "question": "로그인 방식은?", "blocks": "증분: 로그인", "how": "외부 확인",
         "until": "사내 계정으로 시작", "impact": "기능 축소", "source": "discovery-document.md · 시작하기",
         "quote": {"file": "discovery-document.md", "text": "로그인 방식은 아직 정하지 않았다"}},
        {"id": "O-03", "question": "지어낸 질문", "blocks": "이번 빌드",
         "quote": {"file": "discovery-document.md", "text": "원본에 없는 문장을 인용한다"}}],
        "closed": [{"from": "C2", "reason": "not_product"}]}
    table = open_rows.resolve(reply, _candidates(), [], MATERIAL, LEDGER, LAB)
    assert [i.name for i in table.plan] == ["로그인"]
    assert [(r.id, r.question, r.blocks, r.how, r.who, r.when, r.until, r.impact) for r in table.rows] == [
        ("O-01", "정확도는 어떻게 셉니까?", "이번 빌드", "PM 결정", "PM", "빌드 전", "—", "재설계"),
        ("O-02", "로그인 방식은?", "증분: 로그인", "외부 확인", "PM(외부 확인)", "빌드 중", "사내 계정으로 시작", "기능 축소"),
        # Not placed: a conservative row, in the PM's own words — it blocks this build, the PM decides.
        ("O-03", "새 질문", "이번 빌드", "PM 결정", "PM", "빌드 전", "—", "해당 없음")]
    assert table.rows[1].quote == "로그인 방식은 아직 정하지 않았다" and table.rows[1].key.startswith("quote:")
    assert table.rejected == ["지어낸 질문"]
    assert [(c.reason, c.question) for c in table.closed] == [
        ("not_product", "gen 2·4 표기: 빌드 기록에 gen 2·4 제목이 없습니다.")]


def test_a_closing_reason_that_does_not_hold_reopens_the_candidate():
    reply = {"closed": [
        {"from": "C1", "reason": "decided", "by": "decisions.md · go-to-market/gtm-questions.md Q1"},  # Q12 is not Q1
        {"from": "C2", "reason": "decided", "by": "decisions.md · go-to-market/gtm-questions.md Q12"},
        {"from": "C3", "reason": "out_of_scope"}]}       # the PM declared it open: only the PM closes it
    table = open_rows.resolve(reply, _candidates(), [], MATERIAL, LEDGER, LAB)
    assert [r.question for r in table.rows] == [
        "정확도 산정 방식: 보고된 값의 집계 규칙이 기록에 없습니다.", "새 질문"]
    assert [(c.reason, c.by) for c in table.closed] == [
        ("decided", "decisions.md · go-to-market/gtm-questions.md Q12")]


def test_a_duplicate_closes_only_into_a_row_that_is_kept():
    reply = {"questions": [{"id": "O-01", "from": "C1", "question": "정확도?", "who": "PM", "when": "빌드 전"}],
             "closed": [{"from": "C2", "reason": "duplicate", "by": "C1"},
                        {"from": "C3", "reason": "duplicate", "by": "C9"}]}
    table = open_rows.resolve(reply, _candidates(), [], MATERIAL, LEDGER, LAB)
    assert [r.question for r in table.rows] == ["정확도?", "새 질문"]
    assert [c.reason for c in table.closed] == ["duplicate"]


def test_classification_falls_to_the_conservative_side():
    reply = {"questions": [
        {"id": "O-01", "from": "C1", "question": "a", "blocks": "나중에", "how": "법무팀"},
        {"id": "O-01", "from": "C2", "question": "b", "blocks": "증분: 계획에 없음", "how": "개발팀 판단", "until": ""},
        {"id": "O-04", "from": "C3", "question": "c", "blocks": "다음 빌드 착수 판단", "how": "측정 → PM 결정",
         "until": "—", "impact": "재설계"}]}
    rows = open_rows.resolve(reply, _candidates(), [], MATERIAL, LEDGER, LAB).rows
    # Unknown blocks, or an increment the plan does not name → this build; unknown how → a PM decision; no value
    # meanwhile → before build; a repeated ID is renumbered. A measurement the PM then decides is the PM's.
    assert [(r.id, r.blocks, r.how, r.who, r.when, r.until, r.impact) for r in rows] == [
        ("O-02", "이번 빌드", "PM 결정", "PM", "빌드 전", "—", "해당 없음"),
        ("O-01", "이번 빌드", "개발팀 판단", "개발팀", "빌드 전", "—", "해당 없음"),
        ("O-04", "다음 빌드 착수 판단", "측정 → PM 결정", "PM", "빌드 중", "—", "재설계")]


def test_a_reply_without_json_keeps_every_candidate():
    reply, body = open_rows.split_reply("설명.\n# 제목 — Vision\n본문\n")
    assert reply == {} and body.startswith("# 제목")
    reply, body = open_rows.split_reply('```json\n{"closed": []}\n```\n# 제목 — Vision\n')
    assert reply == {"closed": []} and body == "# 제목 — Vision\n"
    assert open_rows.split_reply("```json\n{broken\n```\n# 제목\n")[0] == {}
    assert len(open_rows.resolve({}, _candidates(), [], MATERIAL, LEDGER, LAB).rows) == 3


# ---- the table and the marks ----

def test_the_table_replaces_whatever_the_model_wrote_under_open_questions():
    doc = ("# P — Vision\n\n## Risks and Dependencies\n### Open Questions\n\n| 모델이 쓴 표 |\n|---|\n\n"
           "## Appendix\n본문\n")
    table = open_rows.render(open_rows.Record(rows=[open_rows.Row(
        id="O-01", key="k", question="a|b", who="PM", when="빌드 전", until="—", source="x.md",
        blocks="이번 빌드", how="외부 확인", impact="재설계", checking="확인 중: 법무팀")]), LAB)
    out = open_rows.insert(doc, table)
    assert "모델이 쓴 표" not in out
    assert "| O-01 | a\\|b | 이번 빌드 | 외부 확인 (확인 중: 법무팀) | — | 재설계 | x.md |" in out
    assert out.index("| O-01") < out.index("## Appendix") and out.endswith("본문\n")
    # This layout's heading is found the same way.
    assert "모델이 쓴 표" not in open_rows.insert(doc.replace("### Open Questions", "## 질문"), table)
    # No section: the heading and table go at the end.
    assert open_rows.insert("# P\n", table).endswith("## Questions\n\n" + table + "\n")


def test_the_record_round_trips():
    record = open_rows.Record(rows=[open_rows.Row(id="O-01", key="k", question="q", who="PM", when="빌드 전",
                                                  until="—", source="s")],
                              closed=[open_rows.Closed(key="c", question="q2", reason="answered")])
    assert open_rows.Record.model_validate_json(json.dumps(json.loads(record.model_dump_json()))) == record


# ---- values the development team sets ----

def test_a_builder_value_closed_for_the_team_leaves_the_table_and_keeps_its_source():
    """A spec lists the builder's own values under its open questions. Closing them as decided put them under Do Not Use, and
    AI-DLC's Functional Design asked for them again; "team" keeps them as the team's to set."""
    reply = {"closed": [{"from": "C1", "reason": "team"},
                        {"from": "C3", "reason": "team"}]}   # the PM declared it open: never the team's
    table = open_rows.resolve(reply, _candidates(), [], MATERIAL, LEDGER, LAB)
    team = [c for c in table.closed if c.reason == "team"]
    assert [(c.question, c.source) for c in team] == [
        ("정확도 산정 방식: 보고된 값의 집계 규칙이 기록에 없습니다.", _candidates()[0].source)]
    assert [r.question for r in table.rows] == ["gen 2·4 표기: 빌드 기록에 gen 2·4 제목이 없습니다.", "새 질문"]


def test_the_team_section_is_code_rendered_and_replaces_what_the_model_wrote():
    record = open_rows.Record(closed=[
        open_rows.Closed(key="k1", question="제목 길이: 40자 | 상한 60자", reason="team", source="prototype/spec-as-built.md · 미결 질문"),
        open_rows.Closed(key="k2", question="다른 것", reason="decided", by="decisions.md")])
    body = open_rows.render_team(record, LAB)
    assert body.startswith(LAB["team_intro"])
    assert "| 제목 길이: 40자 \\| 상한 60자 | prototype/spec-as-built.md · 미결 질문 |" in body
    assert "다른 것" not in body
    assert open_rows.render_team(open_rows.Record(), LAB) == LAB["team_none"]

    title, after = LAB["spec"]["team_values"], LAB["spec"]["questions"]
    doc = "# 제목\n\n## 질문\n\n| 표 |\n\n## 개발팀이 정할 값\n모델이 쓴 것\n\n## 쓰지 말 것\n- 없음.\n"
    out = open_rows.insert_section(doc, title, body, after=after)
    assert "모델이 쓴 것" not in out and out.count("## 개발팀이 정할 값") == 1
    assert out.index("## 개발팀이 정할 값") < out.index("## 쓰지 말 것")
    # Without the heading it goes right after the question section.
    out = open_rows.insert_section(doc.replace("## 개발팀이 정할 값\n모델이 쓴 것\n\n", ""), title, body, after=after)
    assert out.index("## 질문") < out.index("## 개발팀이 정할 값") < out.index("## 쓰지 말 것")
    assert "| 표 |" in out



def test_unanswered_non_functional_needs_become_a_candidate(always_asked):
    words = {"constraints.nfr": "비기능 요구"}
    candidates, _ = open_rows.collect(assess(A1, {}), supplement.Supplement(), {SPEC: _SPEC_TEXT}, None, LAB, words, HANDOFF)
    assert [(c.key, c.kind, c.text, c.source) for c in candidates if c.kind == "topic"] == [
        ("topic:constraints.nfr", "topic", "비기능 요구", LAB["missing"])]
    known = supplement.Supplement(answers={"constraints.nfr": supplement.Answer(text="운영팀만 보고 1년 보관", updated_at="t")})
    candidates, _ = open_rows.collect(assess(A1, {}), known, {SPEC: _SPEC_TEXT}, None, LAB, words, HANDOFF)
    assert not [c for c in candidates if c.kind == "topic"]
    # "Don't know" stays a question, sourced from the handoff answer.
    unknown = supplement.Supplement(answers={"constraints.nfr": supplement.Answer(text="", unknown=True, updated_at="t")})
    candidates, _ = open_rows.collect(assess(A1, {}), unknown, {SPEC: _SPEC_TEXT}, None, LAB, words, HANDOFF)
    assert [c.source for c in candidates if c.kind == "topic"] == [HANDOFF]



def test_a_fact_the_pm_moved_to_before_release_carries_what_this_build_uses_meanwhile():
    """The PM's call stands over the model's classification, and what this build runs on meanwhile is the PM's words."""
    question = "실제 카테고리 체계는 언제 받나?"
    candidate = open_rows.Candidate(key="handoff:t", kind="handoff", text=question, question=question, source=HANDOFF)
    reply = {"questions": [{"id": "O-01", "from": "C1", "question": question, "blocks": "이번 빌드", "how": "데이터 수령",
                            "until": "없음", "impact": "재설계"}]}
    moved = {supplement.open_key(question): "모의 체계를 설정으로 두고 쓴다"}
    row = open_rows.resolve(reply, [candidate], [], MATERIAL, LEDGER, LAB, release_only=moved).rows[0]
    assert (row.blocks, row.until, row.when) == ("출시", "PM: 모의 체계를 설정으로 두고 쓴다", "빌드 중")
    # A PM decision is answered, not moved.
    reply["questions"][0]["how"] = "PM 결정"
    row = open_rows.resolve(reply, [candidate], [], MATERIAL, LEDGER, LAB, release_only=moved).rows[0]
    assert row.blocks == "이번 빌드"


def test_the_builder_decisions_spec_as_built_lists_under_its_open_questions_become_candidates():
    """spec-as-built.md writes them under "## 미결 질문", in subsections — a heading the collector did not know, so none of
    them became a candidate and Values the Team Sets came out empty."""
    text = ("# Spec as Built\n\n## 미결 질문\n\n### 빌더 결정 (명세에 없던 값 — 요구사항 아님)\n\n"
            "1. 제목 길이: 지시 40자, 입력 상한 60자\n2. 피드백 메모: 최대 200자\n2-1. 메모 대상: 하나만\n\n"
            "### 빌더의 동작 판단\n\n3. 다시 생성할 때 사진을 다시 보내지 않는다\n\n## 다음 절\n- 아님\n")
    assert [item for _, item in open_rows.spec_items(text)] == [
        "제목 길이: 지시 40자, 입력 상한 60자", "피드백 메모: 최대 200자", "메모 대상: 하나만",
        "다시 생성할 때 사진을 다시 보내지 않는다"]


_NUMBERED_SPEC = """# Spec as Built

## 열린 질문

### B. 빌더 결정

`2026-01-01 10:00 UTC · gen 1`에서:
- **B1.** 메모는 200자까지
- **B2.** 표 정렬: 이름 순
  이름이 같으면 번호 순

  같은 번호는 없음

`2026-01-02 10:00 UTC · gen 2`에서:
- **B3.** 줄 간격 1.6 (B1 유지)

(B1–B3 중 검증이 다룬 것은 없다.)
"""


def test_a_paragraph_after_the_list_is_not_part_of_the_item_before_it():
    assert [item for _, item in open_rows.spec_items(_NUMBERED_SPEC)] == [
        "**B1.** 메모는 200자까지", "**B2.** 표 정렬: 이름 순 이름이 같으면 번호 순 같은 번호는 없음",
        "**B3.** 줄 간격 1.6 (B1 유지)"]


def test_a_specs_own_item_numbers_stay_out_of_what_code_writes():
    """The model reads the number (other files refer to the item by it); the team's table and a fallback row do not show it."""
    material = {SPEC: _NUMBERED_SPEC}
    candidates, _ = _collect(material=material)
    assert candidates[0].text == "B1. 메모는 200자까지"
    reply = {"closed": [{"from": "C1", "reason": "team"}, {"from": "C3", "reason": "team"}]}
    table = open_rows.resolve(reply, candidates, [], material, LEDGER, LAB)
    assert table.rows[0].question.startswith("표 정렬")
    body = open_rows.render_team(table, LAB)
    assert "| 메모는 200자까지 |" in body and "| 줄 간격 1.6 (B1 유지) |" in body
    # A reference inside the copied text is the original's wording: not flagged there, still flagged in the prose.
    doc = f"# P\n\n## {LAB['spec']['team_values']}\n\n{body}\n\n## {LAB['spec']['do_not_use']}\n- B1 값\n"
    assert [f.term for f in lint(doc) if f.kind == "internal"] == ["B1"]


def test_only_a_leading_item_number_is_removed():
    assert open_rows.unnumbered("C1) 색") == "색"
    for text in ("Q3. 질문", "M365 연결", "B1 유지", "A4 용지"):
        assert open_rows.unnumbered(text) == text
