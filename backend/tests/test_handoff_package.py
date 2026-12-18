# backend/tests/test_handoff_package.py — handoff/package and the generate/view/download routes
from __future__ import annotations

import asyncio
import io
import json
import re
import time
import zipfile

import pytest
from fastapi.testclient import TestClient

import aipds.app as app_module
from aipds.app import app, registry
from aipds.handoff import ledger, open_rows, package, supplement
from aipds.handoff.readiness import assess
from aipds.workspace import Workspace
from fakes.fake_runner import FakeRunner
from fakes.in_memory_s3 import FakeS3Store
from test_handoff_readiness import A1, B, D, QUESTIONS


@pytest.fixture(autouse=True)
def _no_always_asked(monkeypatch):
    """The tests here are about other things; the question asked whatever the material holds (supplement.ALWAYS_ASKED) is
    checked on its own, with `always_asked`."""
    monkeypatch.setattr(supplement, "ALWAYS_ASKED", frozenset())


@pytest.fixture
def always_asked(monkeypatch):
    monkeypatch.setattr(supplement, "ALWAYS_ASKED", frozenset({"constraints.nfr"}))


def _vision(open_table: str) -> str:
    """A vision.md — the spec of this build — with every section build_prompt asks for. Only the question table is
    swapped in. Other sections have tables too — the questions are only the table under the question heading."""
    return f"""# 샘플몰 안전ON — 1차 빌드 명세

## 인계 상태
- 빌드 종류: 1차 빌드. [discovery-document.md · Launch Plan]
- 검증: 사내 동료가 역할을 대신했다. [validation-plan.md]

## 요약
지점 안전 서명을 전자로 바꾼다. [discovery-document.md · Press Release]

## 배경
- 종이 서명을 모으는 데 월 30~60시간이 든다. [decisions.md · use-case-intake/use-case-intake-questions.md Q2]
모든 안전 서류가 전자로 남는다. [discovery-document.md · Positioning]
| User Type | Description | Primary Need |
|---|---|---|
| 지점 담당자 | 21명 | 누락자 추적 [use-case-intake/use-cases.md · 대상] |

## 이번 빌드의 범위
발송과 서명 수집이 끝까지 동작한다. [discovery-document.md · Launch Plan]

## 요구사항
### 지점 담당자
1. 대상을 지정해 발송한다 [PM 결정]. [discovery-document.md · Launch Plan]
| Feature | Description | Why it cannot wait |
|---|---|---|
| 발송 | 대상 지정 후 발송 | 첫 사용 장면 [discovery-document.md · Launch Plan] |
| 완료율 목표 | 95% | [decisions.md · use-case-intake/use-case-intake-questions.md Q1] |
- NFR: 새 요구사항 없음. [discovery-document.md · Launch Plan]

## 질문
{open_table}
## 쓰지 말 것
- 없음. [discovery-document.md · Launch Plan]

## 개발팀이 정할 값
없음.

## 먼저 완성할 흐름
1. 발송 → 서명. [discovery-document.md · Launch Plan]

## 완료 기준
1. 발송한 대상이 서명하면 완료로 바뀐다. [discovery-document.md · Launch Plan]

## 이번 빌드에서 하지 않는 것
- HR 연동 → 증분: HR 연동. [discovery-document.md · Launch Plan]

## 위험과 가정
| Risk or assumption | Likelihood | Impact | Mitigation |
|---|---|---|---|
| 법무 불인정 | Medium | High | 범위 재설계 [discovery-document.md · Build Decision] |

## 진행 조건
- 이 문서의 값이 우선한다. [discovery-document.md · Launch Plan]
"""


#: An increments.md with every section build_increments_prompt asks for.
_INC = """# 샘플몰 안전ON — 증분 목록

## 출시 방식과 증분
1차 빌드 뒤 증분을 모두 더한 다음 한 번에 출시한다. [discovery-document.md · Launch Plan]

## 출시 판정 기준
| Criterion | Target | Measurable from | Source |
|---|---|---|---|
| 완료율 | 95% | 1차 빌드 | [decisions.md · use-case-intake/use-case-intake-questions.md Q1] |

## 순서
| 순서 | 증분 | 담는 것 | 걸린 질문 | 시작 전 물을 질문 | 착수 전제 | 반복 | 확정 여부 |
|---|---|---|---|---|---|---|---|
| 1 | HR 연동 | 대상 자동 지정 | — | — | — | 아니오 | 제안 [discovery-document.md · Launch Plan] |

## 증분: HR 연동
### 목적과 순서 이유
- 대상을 손으로 넣지 않는다. [discovery-document.md · Launch Plan]
### 완료 기준
1. HR 명단으로 대상이 채워진다. [discovery-document.md · Launch Plan]

## 출시 준비
- 법무 검토. [discovery-document.md · Build Decision]

## 이후 방향
- 모든 안전 서류가 전자로 남는다. [discovery-document.md · Positioning]
"""


#: An open decision that cites a source path from the included originals (B).
_OPEN = _vision("""| ID | 질문 | 막는 것 | 답하는 방법 | 그동안 | 기본값과 다르면 | 근거 |
|---|---|---|---|---|---|---|
| O-01 | 상담 이력의 보존 기간은? | 이번 빌드 | PM 결정 | — | 재설계 | use-case-intake/use-cases.md |
""")


def _step_of(prompt: str) -> str:
    if "whose numbers do not all appear in" in prompt:
        return "fill"
    if "Rewrite only those lines" in prompt:
        return "rewrite"
    if "Write the options" in prompt:
        return "options"
    if f"## Write {package.INCREMENTS}" in prompt:
        return "increments"
    if f"## Write {package.VISION}" in prompt:
        return "vision"
    raise AssertionError("prompt names no step")


def _writer(calls: list | None = None, *, fail_at: str | None = None, error=None,
            doc: str = _OPEN, options: str = '{"questions": []}', reply: dict | None = None,
            fill_reply: str = '{"items": []}', increments: str = _INC):
    """A fake model that returns each step's result. Fails at the `fail_at` step."""
    async def call(prompt, progress=None):
        step = _step_of(prompt)
        if calls is not None:
            calls.append((step, prompt))
        if step == fail_at:
            raise error or RuntimeError("AccessDenied: arn:aws:iam::123:role/x")
        if step == "options":
            return options
        if step == "rewrite":
            return '{"lines": []}'
        if step == "fill":
            return fill_reply
        if step == "increments":
            return "머리말은 버려진다.\n" + increments
        fence = f"```json\n{json.dumps(reply, ensure_ascii=False)}\n```\n" if reply is not None else ""
        return fence + "머리말은 버려진다.\n" + doc
    return call


def _workspace_reader(files):
    async def read(path):
        if path not in files:
            raise FileNotFoundError(path)
        return files[path]
    return read


def _run(coro):
    return asyncio.run(coro)


async def _generate(s3, files, call, *, resume=False, paths=B, fresh=False):
    """Runs the generation as the route does once the PM has judged the handoff (a record with no judgment gets "proceed")."""
    record = await supplement.load(s3)
    if record.gate is None:
        record.gate = supplement.Gate(decision="proceed", updated_at="2026-12-01T00:00:00Z")
        await supplement.save(s3, record)
    state = assess(paths, {})
    started = await package.start(s3, state, resume=resume)
    return await package.run(s3, read=_workspace_reader(files), paths=paths, readiness=state,
                             language="ko", call=call, started=started, fresh=fresh)


def _flat(text: str) -> str:
    """The prompt with line breaks removed — so phrase lookups do not depend on where lines wrap."""
    return " ".join(text.split())


def _facts(prompt: str) -> dict:
    return json.loads(prompt.split("```json\n", 1)[1].split("\n```", 1)[0])


# ---- sources and prompt ----

def test_sources_skip_build_instructions_design_and_survey_forms_and_lead_with_the_document():
    paths = [D + "prototype/build-instructions.md", D + "prototype/design-context.md",
             D + "prototype/validation-questionnaire.md", D + "prototype/prototype-spec.md",
             D + "envision/pain-point-questions.md", D + "discovery-document.md",
             "aiplc-docs/audit.md", "prototype/src/app.ts"]
    assert package.select_sources(paths) == [
        D + "discovery-document.md", D + "prototype/prototype-spec.md",
        D + "envision/pain-point-questions.md"]


def test_the_archive_keeps_the_document_and_its_evidence_but_not_process_files():
    """Observed (harness trial ws-g): the side that received only the originals carried the build
    instructions' tech stack over as the production stack.
    Observed (ws-g instance package): 15 of the 26 originals were question files — the answers are in the decision ledger."""
    paths = [D + "prototype/build-instructions.md", D + "prototype/design-context.md",
             D + "prototype/validation-questionnaire.md", D + "discovery-document.md",
             D + "envision/pain-point-questions.md", D + "prototype/build-decision-questions.md",
             D + "prototype/validation-results.md", D + "solution-analysis/identified-solutions.md",
             "aiplc-docs/audit.md", D + "prototype/odd-name.md"]
    texts = {p: "# 문서\n" for p in package.archive_candidates(paths)}
    # A question file named otherwise is told by its answer slots.
    texts[D + "prototype/odd-name.md"] = "## Question 1\n무엇?\n\n[Answer]: A\n"
    assert list(package.archive_originals(texts)) == [
        D + "discovery-document.md", D + "prototype/validation-results.md",
        D + "solution-analysis/identified-solutions.md"]


def test_the_prompt_asks_only_for_what_the_files_do_not_give():
    path = D + "use-case-intake/use-case-intake-questions.md"
    state = assess(B + [path], {path: QUESTIONS})
    record = supplement.Supplement(
        answers={"problem.evidence": supplement.Answer(text="인터뷰 5명"),
                 "assumptions.failure_reasons": supplement.Answer(unknown=True)},
        confirmed={path + "#1": "t"})
    lab = package._labels("ko")
    candidates, _ = open_rows.collect(state, record, {}, None, lab, ledger.labels("ko")["topics"],
                                      "decisions.md · 인계 시 보완(PM)")
    prompt = package.build_prompt(language="ko", readiness=state, record=record,
                                  sources={D + "use-case-intake/use-cases.md": "UC1 고객 문의"},
                                  candidates=candidates)
    assert "<<<FILE aiplc-docs/discovery/use-case-intake/use-cases.md>>>" in prompt
    assert "UC1 고객 문의" in prompt and "Write in Korean" in prompt
    assert "cite them instead of copying" in _flat(prompt)
    assert "## 이번 빌드에서 하지 않는 것" in prompt and "## 질문" in prompt and "## 인계 상태" in prompt
    assert '"이번 빌드"' in prompt and '"증분: <a name from your plan>"' in prompt and '"외부 확인"' in prompt
    assert '"plan"' in prompt and "[프로토타입 값]" in prompt
    assert "at most about 20,000 characters" in prompt
    facts = _facts(prompt)
    assert facts["PM answers given at handoff"] == [
        {"topic": package._SUPPLEMENT_TOPICS["problem.evidence"], "answer": "인터뷰 5명"}]
    # What the PM could not answer is a candidate, not a fact; the answered topic is neither.
    assert "(topic) | source: decisions.md · 인계 시 보완(PM) | says: 실패할 가능성이 가장 큰 이유" in prompt
    assert "C1 (topic) | source: 재료 없음 | says: 지금 풀어야 하는 이유" in prompt
    assert "문제가 실제로 있다는 근거" not in prompt
    assert "confirmed_by_pm" not in prompt and "handoff_answers" not in prompt


def test_english_projects_get_english_labels():
    prompt = package.build_prompt(language="en", readiness=assess(B, {}),
                                  record=supplement.Supplement(), sources={})
    assert "Write in English" in prompt and '"This build"' in prompt and "## Handoff Status" in prompt
    assert open_rows.render(open_rows.Record(), package._labels("en")).startswith(
        "| ID | Question | Blocks | How it is answered | Meanwhile | If it differs | Source |")


def test_clean_output_drops_a_preface_and_refuses_an_empty_document():
    assert package.clean_output("네, 작성했습니다.\n\n# 제목\n본문\n") == "# 제목\n본문\n"
    assert package.clean_output("제목 없는 본문\n") == "제목 없는 본문\n"
    with pytest.raises(ValueError):
        package.clean_output("   \n ")


# ---- checks ----

def _kinds(findings, kind):
    return [(f.line, f.term) for f in findings if f.kind == kind]


def test_lint_finds_technology_vague_words_and_internal_notation():
    doc = "\n".join([
        "상담 이력을 PostgreSQL에 저장하는가?",
        "Bedrock 호출 없이 고정 문장으로 답했다",
        "모델은 us.anthropic.claude-sonnet-4-5-20250929-v1:0",
        "포트 3000에서 띄운다",
        "리액트로 화면을 만든다",
        "고객이 빠르게 답을 받는가?",
        "The flow is user-friendly",
        "H3 가설의 통과 기준은? confirmed_by_pm=true",
    ])
    found = {(f.line, f.kind, f.term) for f in package.lint(doc)}
    assert (1, "tech", "PostgreSQL") in found
    assert (2, "tech", "Bedrock") in found
    assert any(line == 3 and "anthropic" in term for line, _, term in found)
    assert (4, "tech", "포트 3000") in found
    assert (5, "tech", "리액트") in found
    assert (6, "vague", "빠르게") in found
    assert (7, "vague", "user-friendly") in found
    assert (8, "internal", "H3") in found and (8, "internal", "confirmed_by_pm=true") in found


def test_lint_leaves_ordinary_product_language_and_citations_alone():
    doc = "\n".join([
        "# 열린 결정",
        "생성 10/08 14:20 · Express 배송 고객",
        "매장 300곳의 상담원이 질문 후 3초 안에 첫 답을 보는가?",
        "근거: go-to-market/gtm-questions.md Q14 · discovery-document.md",
    ])
    assert [f for f in package.lint(doc) if f.kind != "structure"] == []


def test_lint_skips_the_cited_heading_of_an_original():
    """A citation copies the original's heading as rule 6 asks. A number in that heading is a locator, not a leak — flagging
    it asked for a regeneration that could never clear it."""
    doc = "\n".join([
        "- 서명 기한은 지점마다 다르다 [prototype/spec-as-built.md · 발송 규칙 (B3)].",
        "| O-02 | 서명 기한은? | PM | 빌드 전 | — | prototype/spec-as-built.md · 발송 규칙 (B3) |",
        "- 재발송 기능(B3)을 먼저 만든다 [prototype/spec-as-built.md · 추가 기능].",
    ])
    assert _kinds(package.lint(doc), "internal") == [(3, "B3")]


def test_a_missing_vision_section_is_flagged():
    """The start request names the sections to follow as written; without one, the run has nothing to read there."""
    assert _kinds(package.lint(_OPEN), "structure") == []
    cut = _OPEN.replace("## 쓰지 말 것", "## 나중에")
    assert [term for _, term in _kinds(package.lint(cut), "structure")] == ["쓰지 말 것"]


def test_the_requirements_end_with_an_nfr_line():
    """One line stating this build's non-functional needs, or that there are none new, keeps the scope from growing
    quietly (AI-DLC TTT). The prompt asks for it; the check flags its absence."""
    prompt = package.build_prompt(language="en", readiness=assess(B, {}), record=supplement.Supplement(), sources={})
    assert 'starts with "NFR:"' in _flat(prompt)
    line = "- NFR: 새 요구사항 없음. [discovery-document.md · Launch Plan]\n"
    bare = _OPEN.replace(line, "")
    assert bare != _OPEN
    assert [term for _, term in _kinds(package.lint(bare), "structure")] == ["요구사항 · NFR"]
    for nfr in ("NFR: 보안·인증은 현재 체계를 따른다. 새 요구 없음.\n", "- **NFR**: 재료 없음\n"):
        assert _kinds(package.lint(_OPEN.replace(line, nfr)), "structure") == []
    # The line belongs to the requirements: one in another section does not count.
    elsewhere = bare.replace("## 배경\n", "## 배경\nNFR: 새 요구 없음\n", 1)
    assert [term for _, term in _kinds(package.lint(elsewhere), "structure")] == ["요구사항 · NFR"]


_TRIAGED = _vision("""| ID | 질문 | 막는 것 | 답하는 방법 | 그동안 | 기본값과 다르면 | 근거 |
|---|---|---|---|---|---|---|
| O-01 | 증빙 기록의 보존 기간은 얼마인가? | 이번 빌드 | 외부 확인 (확인 중: 법무팀) | — | 재설계 | discovery-document.md · Build Decision |
| O-02 | 개인 링크의 유효 기간은? | **이번 빌드** | PM 결정 | 없음 | 재설계 | envision/prfaq-clarifying-questions.md Q3 |
| O-03 | 지원 외국어의 최종 목록은? | 이번 빌드 | PM 결정 | 목록을 바꿀 수 있게 두고 영어·베트남어로 시작 | 영향 작음 | prototype/prototype-spec.md |
| O-04 | 파일럿 개발 규모는? | 이번 빌드 | 개발팀 판단 | — | 해당 없음 | go-to-market/gtm-questions.md Q9 |
| O-05 | 만족도 버튼의 형태는? | 증분: 만족도 조사 | PM 결정 | — | 영향 작음 | go-to-market/gtm-questions.md Q15 |
| O-06 | 확인 문제의 통과 기준은? | 이번 빌드 | 측정 → PM 결정 | — | 재설계 | legal/somewhere.md |
| O-07 | 지점당 단말 대수는? | 나중에 | PM 결정 | — | 영향 작음 | discovery-document.md |
""")
_SRC = [D + "discovery-document.md", D + "envision/prfaq-clarifying-questions.md",
        D + "prototype/prototype-spec.md", D + "go-to-market/gtm-questions.md"]

#: Questions the Discovery document raises in so many words — the quotes the fake model cites for its additions.
_RAISED = {
    "증빙 기록의 보존 기간은 얼마인가?": ("이번 빌드", "외부 확인", "—"),
    "개인 링크의 유효 기간은?": ("이번 빌드", "PM 결정", "—"),
    "지원 외국어의 최종 목록은?": ("이번 빌드", "PM 결정", "목록을 바꿀 수 있게 두고 영어·베트남어로 시작"),
    "파일럿 개발 규모는?": ("이번 빌드", "개발팀 판단", "—"),
    "확인 문제의 통과 기준은?": ("이번 빌드", "PM 결정", "—"),
}
_RAISING_DOC = "# 디스커버리 문서\n\n" + "\n".join(f"- 아직 정하지 않음: {q}" for q in _RAISED) + "\n"
#: A fully sourced project (no topic candidates), with that document.
_RAISING_FILES = {p: f"# {p}\n" for p in A1} | {D + "discovery-document.md": _RAISING_DOC}
#: A vision whose Open Questions section is left to code.
_BLANK = _vision("")


def _reply(raised=_RAISED) -> dict:
    return {"questions": [
        {"id": f"O-{i:02d}", "question": q, "blocks": blocks, "how": how, "until": until, "impact": "재설계",
         "source": "discovery-document.md · 미결",
         "quote": {"file": "discovery-document.md", "text": f"아직 정하지 않음: {q}"}}
        for i, (q, (blocks, how, until)) in enumerate(raised.items(), start=1)], "closed": []}


def test_open_decisions_split_into_before_and_during_build_and_external_checks():
    """Only what blocks this build is asked at handoff — an increment's questions wait for it. A row with nothing to build
    meanwhile is asked; one with a default is folded away. An unknown "blocks" value is taken as this build, and the
    development team's findings are not the PM's."""
    found = package.open_questions(_TRIAGED, "ko")
    assert [(q.id, q.blocking, q.external) for q in found] == [
        ("O-01", True, True), ("O-02", True, False), ("O-03", False, False),
        ("O-06", True, False), ("O-07", True, False)]
    assert found[2].until == "목록을 바꿀 수 있게 두고 영어·베트남어로 시작"
    assert found[0].until == "" and found[3].until == ""


def test_a_triage_without_grounds_is_flagged():
    """Each row cites a location in the included originals and says what it blocks — one of the values, or an increment
    the plan names."""
    found = package.lint(_TRIAGED, sources=_SRC)
    assert [term for _, term in _kinds(found, "triage")] == ["O-06", "나중에"]
    planned = package.lint(_TRIAGED, sources=_SRC, plan=["HR 연동"])
    assert [term for _, term in _kinds(planned, "triage")] == ["증분: 만족도 조사", "O-06", "나중에"]
    # A table missing the timing/source columns is flagged on its header row.
    old = _vision("| ID | 질문 | 답할 사람 |\n|---|---|---|\n| O-01 | 보존 기간 | PM |\n")
    assert [term for _, term in _kinds(package.lint(old), "triage")] == ["시점", "근거"]


def test_the_previous_prd_is_read_from_its_ninth_section():
    """In the previous structure's PRD, section 9 is the open questions. A heading without the number
    is found too (observed ws-g)."""
    prd = ("# P\n\n## 5. 요구사항\n| 1 | x | PM |\n\n## 열린 질문\n\n"
           "| # | 질문 | 답할 사람 |\n|---|---|---|\n| 1 | 보존 기간(R-08) | PM |\n"
           "| 2 | 저장 용량 | 개발팀 |\n")
    assert [(q.id, q.question) for q in package.open_questions(prd, "ko", kind="prd")] == [
        ("1", "보존 기간(R-08)")]


# ---- decision ledger and step-by-step generation ----

def test_steps_write_the_open_decisions_then_the_ledger_and_readme():
    s3 = FakeS3Store()
    files = {p: f"# {p}\n" for p in B}
    calls: list = []
    done = _run(_generate(s3, files, _writer(calls)))
    assert done.status == "ready" and done.origin == "B"
    # If the open decisions include a before-build PM decision, options are generated.
    assert [step for step, _ in calls] == ["vision", "increments", "options"]
    assert [s.status for s in done.steps] == ["done", "done", "done"]
    assert done.files == ["README.md", "start-prompt.md", "project-rules.md", "vision.md", "increments.md",
                          "decisions.md"]
    assert set(done.sources) == set(package.select_sources(B))
    assert s3.blobs[package.PACKAGE_PREFIX + "vision.md"].startswith("# 샘플몰 안전ON — 1차 빌드 명세")
    assert s3.blobs[package.PACKAGE_PREFIX + "increments.md"].startswith("# 샘플몰 안전ON — 증분 목록")
    # The increments step reads the vision just written.
    assert "<<<FILE vision.md>>>" in calls[1][1] and "1차 빌드 명세" in calls[1][1]
    prompt = s3.blobs[package.PACKAGE_PREFIX + "start-prompt.md"]
    assert f"/aidlc {package.AIDLC_PLAN} \"./project-handoff/vision.md를 기준으로 이번 빌드를 구현한다." in prompt and "$aidlc" in prompt
    assert "./project-handoff/discovery/에 있으니 discovery-document.md부터" in prompt
    assert s3.blobs[package.PACKAGE_PREFIX + "decisions.md"].startswith("# 결정 장부")
    readme = s3.blobs[package.PACKAGE_PREFIX + "README.md"]
    assert readme.startswith("# 개발 인계 패키지")
    assert (readme.index("start-prompt.md") < readme.index("1. `vision.md`") < readme.index("2. `increments.md`")
            < readme.index("3. `decisions.md`"))
    assert all("build-instructions" not in prompt for _, prompt in calls)
    assert done.findings == []


@pytest.mark.parametrize("error, reason", [
    (RuntimeError("AccessDenied: arn:aws:iam::123:role/x"), "generation_failed"),
    (ValueError("empty document"), "malformed_output"),
])
def test_a_failed_step_is_reported_without_the_raw_error(error, reason):
    s3 = FakeS3Store()
    files = {p: f"# {p}\n" for p in B}
    failed = _run(_generate(s3, files, _writer(fail_at="vision", error=error)))
    assert failed.status == "failed" and failed.error == reason
    assert [(s.status, s.error) for s in failed.steps] == [("failed", reason), ("pending", None), ("pending", None)]
    assert "arn:aws" not in s3.blobs[package.MANIFEST_KEY]


def test_a_failed_options_step_leaves_the_package_complete():
    s3 = FakeS3Store()
    files = {p: f"# {p}\n" for p in B}
    done = _run(_generate(s3, files, _writer(fail_at="options")))
    assert done.status == "ready" and done.error is None
    assert [(s.status, s.error) for s in done.steps][-1] == ("failed", "generation_failed")
    assert _run(package.load_options(s3)) == {}


async def _interrupted_after_open_async(s3, files):
    """Builds the state of a restart cutting off the options step midway."""
    started = await package.start(s3, assess(B, {}))
    steps = package.fresh_steps()
    steps[0] = steps[0].model_copy(update={"status": "done"})
    steps[1] = steps[1].model_copy(update={"status": "done"})
    steps[2] = steps[2].model_copy(update={"status": "running"})
    await s3.put(package.PACKAGE_PREFIX + package.VISION, _OPEN)
    await s3.put(package.PACKAGE_PREFIX + package.INCREMENTS, _INC)
    sources = await package.read_sources(_workspace_reader(files), package.select_sources(B))
    # Interrupted after the PM judged the handoff (the route builds nothing before that).
    record = supplement.Supplement(gate=supplement.Gate(decision="proceed", updated_at="2026-12-01T00:00:00Z"))
    await supplement.save(s3, record)
    await s3.put(package.MANIFEST_KEY, started.model_copy(update={
        "steps": steps, "sources": {p: package.digest(t) for p, t in sources.items()},
        "supplement": package.digest(record.model_dump_json())}).model_dump_json())


def _interrupted_after_open(s3, files):
    _run(_interrupted_after_open_async(s3, files))


def test_view_reports_an_interrupted_run_as_resumable_and_resuming_runs_only_the_rest():
    s3 = FakeS3Store()
    files = {p: f"# {p}\n" for p in B}
    _interrupted_after_open(s3, files)
    v = _run(package.view(s3, read=_workspace_reader(files), paths=B, running=False))
    assert v.manifest.status == "interrupted" and v.resumable
    assert [(s.status, s.error) for s in v.manifest.steps] == [
        ("done", None), ("done", None), ("failed", "interrupted")]
    calls: list = []
    done = _run(_generate(s3, files, _writer(calls), resume=True))
    assert done.status == "ready" and [step for step, _ in calls] == ["options"]
    # The resumed options step also receives the stored open decisions.
    assert "O-01 | 상담 이력의 보존 기간은?" in calls[0][1]


def test_resuming_after_the_sources_changed_starts_over():
    """Documents written from changed originals and documents written from old originals must not mix in one package."""
    s3 = FakeS3Store()
    files = {p: f"# {p}\n" for p in B}
    _interrupted_after_open(s3, files)
    files[D + "use-case-intake/use-cases.md"] = "# 바뀜\n"
    v = _run(package.view(s3, read=_workspace_reader(files), paths=B, running=False))
    assert not v.resumable and v.stale
    calls: list = []
    _run(_generate(s3, files, _writer(calls), resume=True))
    assert [step for step, _ in calls] == ["vision", "increments", "options"]


def test_a_running_step_reports_thinking_then_received_characters(monkeypatch):
    monkeypatch.setattr(package, "_PROGRESS_EVERY_S", 0.01)
    s3 = FakeS3Store()
    files = {p: f"# {p}\n" for p in B}
    snapshots: list = []
    put = s3.put

    async def recording_put(key, content):
        if key == package.MANIFEST_KEY:
            snapshots.append(json.loads(content))
        return await put(key, content)
    s3.put = recording_put

    async def call(prompt, progress):
        if _step_of(prompt) == "vision":
            progress(0, True)
            await asyncio.sleep(0.05)
            progress(500, False)
            await asyncio.sleep(0.05)
            return _OPEN
        return '{"questions": []}'

    _run(_generate(s3, files, call))
    first = [m["steps"][0] for m in snapshots if m["steps"] and m["steps"][0]["status"] == "running"]
    assert any(s["thinking"] and s["chars"] == 0 for s in first)
    assert any(s["chars"] == 500 and not s["thinking"] for s in first)
    # A late-arriving progress record does not overwrite "done".
    assert snapshots[-1]["status"] == "ready"
    assert [s["status"] for s in snapshots[-1]["steps"]] == ["done", "done", "done"]


def test_view_reports_stale_and_supplement_changes_after_ready():
    s3 = FakeS3Store()
    files = {p: f"# {p}\n" for p in B}

    async def go():
        await _generate(s3, files, _writer())
        fresh = await package.view(s3, read=_workspace_reader(files), paths=B, running=False)
        assert fresh.stale == [] and not fresh.supplement_changed
        assert set(fresh.files) == set(package.FILES)
        files[D + "use-case-intake/use-cases.md"] = "# 바뀜\n"
        added = D + "product-strategy/strategy-questions.md"
        files[added] = "# 새 원본\n"
        await supplement.save(s3, supplement.Supplement(
            answers={"goals.success": supplement.Answer(text="처리 시간 절반")}))
        later = await package.view(s3, read=_workspace_reader(files), paths=B + [added],
                                   running=False)
        assert later.stale == sorted([D + "use-case-intake/use-cases.md", added])
        assert later.supplement_changed
    _run(go())


def test_an_old_manifest_with_prd_checks_is_still_readable():
    """If a manifest from the previous structure (check kinds acceptance, ai_goal) cannot be read, the package looks as if it does not exist."""
    s3 = FakeS3Store()
    _run(s3.put(package.MANIFEST_KEY, json.dumps({
        "status": "ready", "started_at": "t", "files": ["PRD.md"], "steps": [],
        "findings": [{"file": "PRD.md", "line": 3, "term": "G-01", "kind": "ai_goal"}]})))
    assert _run(package.load_manifest(s3)).findings[0].kind == "ai_goal"


def test_the_package_lives_outside_the_agent_workspace():
    from aipds.runner import AgentRunner
    from aipds.workspace_sync import is_synced_key
    for name in package.FILES + (package.OPTIONS, "manifest.json"):
        key = package.PACKAGE_PREFIX + name
        assert not is_synced_key(key)
        assert not key.startswith(AgentRunner._RESTORE_PREFIXES)


def _read_timeout():
    from botocore.exceptions import ReadTimeoutError
    return ReadTimeoutError(endpoint_url="https://bedrock-runtime.ap-northeast-2.amazonaws.com")


def _chain(outer: Exception, cause: Exception) -> Exception:
    outer.__cause__ = cause
    return outer


@pytest.mark.parametrize("make", [
    _read_timeout,
    # Observed shape: a stream read timeout comes up wrapped as the cause of another exception.
    lambda: _chain(RuntimeError("stream failed"), _read_timeout()),
    lambda: TimeoutError("The read operation timed out"),
])
def test_a_wrapped_read_timeout_is_reported_as_a_timeout(make):
    s3 = FakeS3Store()
    failed = _run(_generate(s3, {}, _writer(fail_at="vision", error=make())))
    assert failed.error == "timeout"
    assert failed.steps[0].error == "timeout"


def test_hitting_the_output_cap_is_reported_as_too_long():
    class MaxTokensReachedException(Exception):
        pass
    s3 = FakeS3Store()
    failed = _run(_generate(s3, {}, _writer(fail_at="vision", error=_chain(
        RuntimeError("agent loop"), MaxTokensReachedException("Model stopped generating")))))
    assert failed.error == "too_long" and failed.steps[0].error == "too_long"


_DOC = D + "discovery-document.md"


def test_a_long_discovery_document_reaches_the_vision_whole():
    """Observed (a workshop run): a per-file cap of 40,000 characters cut a 45,144-character Discovery document, and what it
    cut was the tail — the rules append the Go-to-Market part last, so the launch plan and the success monitoring were lost."""
    s3 = FakeS3Store()
    tail = "## 오픈 계획\n- 목표 오픈일: 12월 말\n"
    files = {p: f"# {p}\n" for p in B} | {
        _DOC: "# Discovery\n" + "가" * 60_000 + "\n" + tail}
    calls: list = []
    done = _run(_generate(s3, files, _writer(calls)))
    assert done.status == "ready" and done.truncated == []
    vision = dict(calls)["vision"]
    assert tail in vision and "[… truncated]" not in vision
    assert tail in dict(calls)["options"]


def test_material_over_the_cap_fails_the_build_instead_of_cutting_or_leaving_out_files(monkeypatch):
    monkeypatch.setattr(package, "_MAX_MATERIAL_CHARS", 1_000)
    s3 = FakeS3Store()
    files = {p: f"# {p}\n" for p in B} | {D + "prioritization/ranking.md": "# Ranking\n" + "가" * 2_000}
    calls: list = []
    failed = _run(_generate(s3, files, _writer(calls)))
    assert failed.status == "failed" and failed.error == "material_too_large"
    assert calls == []


def test_options_over_the_cap_fail_alone_and_the_package_is_complete(monkeypatch):
    """The options read the question files, which vision.md does not — their material can pass the cap on its own."""
    monkeypatch.setattr(package, "_MAX_MATERIAL_CHARS", 3_000)
    s3 = FakeS3Store()
    notes = D + "envision/notes-questions.md"
    files = {p: f"# {p}\n" for p in B} | {_QFILE: QUESTIONS, notes: "가" * 5_000}
    calls: list = []
    done = _run(_generate(s3, files, _writer(calls), paths=[*B, notes]))
    assert done.status == "ready" and done.truncated == []
    assert [step for step, _ in calls] == ["vision", "increments"]
    assert [(s.name, s.status, s.error) for s in done.steps] == [
        ("vision", "done", None), ("increments", "done", None), ("options", "failed", "material_too_large")]


def test_the_handoff_writer_waits_long_and_reports_stream_progress(monkeypatch):
    """With the Strands default read limit (120 seconds), the first output of a large project cannot be
    awaited (observed). Progress comes from the Strands callback's body chunks (data) and thinking (reasoningText)."""
    import sys
    import types

    made = []

    class FakeModel:
        def __init__(self, **kwargs):
            made.append(kwargs)

    class FakeAgent:
        def __init__(self, **kwargs):
            self.callback = kwargs.get("callback_handler")

        async def invoke_async(self, prompt):
            if self.callback:
                # Opus 5.5 thinking arrives without content by default (display "omitted") — only the marker.
                self.callback(reasoningText="", delta={}, reasoning=True)
                self.callback(data="안녕")
                self.callback(data="하세요")
            return "ok"

    strands = types.ModuleType("strands")
    strands.Agent = FakeAgent
    models = types.ModuleType("strands.models")
    models.BedrockModel = FakeModel
    monkeypatch.setitem(sys.modules, "strands", strands)
    monkeypatch.setitem(sys.modules, "strands.models", models)
    monkeypatch.setattr(app_module, "project_model", lambda pid: "model-x")

    events = []
    asyncio.run(app_module.handoff_writer_factory("p")("hi", lambda n, t: events.append((n, t))))
    asyncio.run(app_module.questionnaire_agent_factory("p")("hi"))
    handoff, questionnaire = made
    assert handoff["max_tokens"] == 64000
    assert handoff["boto_client_config"].read_timeout == package.CALL_TIMEOUT_S
    assert "boto_client_config" not in questionnaire
    assert events == [(0, True), (2, False), (3, False)]


# ---- options for supplementary questions ----

def _asked():
    return [q for q in package.open_questions(_TRIAGED, "ko") if q.blocking and not q.external]


def test_options_keep_only_grounded_unmarked_choices_in_a_neutral_order():
    reply = "```json\n" + json.dumps({"questions": [
        {"id": "O-02", "options": [
            {"text": "7일", "source": "go-to-market/gtm-questions.md Q4"},
            {"text": "30일", "source": "discovery/envision/prfaq-clarifying-questions.md Q2"},
            {"text": "1년", "source": "legal/somewhere.md"},          # not an included original
            {"text": "30일", "source": "envision/prfaq-clarifying-questions.md"}]},  # duplicate
        {"id": "O-06", "options": [
            {"text": "2개 (추천)", "source": "envision/prfaq-clarifying-questions.md Q3"},
            {"text": "3개", "source": "envision/prfaq-clarifying-questions.md Q3"}]},
        {"id": "O-07", "options": [
            {"text": "2대", "source": "discovery-document.md"}]},
        {"id": "O-99", "options": [
            {"text": "x", "source": "discovery-document.md"},
            {"text": "y", "source": "discovery-document.md"}]},
    ]}, ensure_ascii=False) + "\n```"
    options = package.parse_options(reply, _asked(), _SRC)
    by_id = {q.id: options.get(supplement.open_key(q.question)) for q in _asked()}
    assert sorted(o.text for o in by_id["O-02"]) == ["30일", "7일"]
    assert by_id["O-06"] is None   # recommendation marker → free-text
    assert by_id["O-07"] is None   # fewer than two grounded options → free-text
    assert len(options) == 1       # unknown ids are dropped
    # The order is determined by the text, not by the order the model gave.
    flipped = reply.replace('"7일"', '"__"').replace('"30일", "source": "discovery',
                                                    '"7일", "source": "discovery').replace('"__"', '"30일"')
    again = package.parse_options(flipped, _asked(), _SRC)
    key = supplement.open_key(_asked()[0].question)
    assert [o.text for o in again[key]] == [o.text for o in by_id["O-02"]]
    with pytest.raises(ValueError):
        package.parse_options("보기를 만들 수 없습니다.", _asked(), _SRC)


def test_an_option_that_points_at_another_option_is_dropped():
    """Observed (ws-g instance generation): "위 전체 항목에 … 추가" ("add … to all of the above") showed up
    first after reordering. A "위" inside a word, as in "범위의" or "위험성평가", is left alone."""
    src = "envision/prfaq-clarifying-questions.md Q7"
    texts = ["서명 시각과 단말만 남긴다.", "위 전체 항목에 영상 시청 기록을 추가한다.",
             "위험성평가 참여 기록까지 남긴다.", "법무가 정한 범위의 항목만 남긴다.",
             "All of the above, plus video logs."]
    reply = json.dumps({"questions": [{"id": "O-02", "options": [
        {"text": t, "source": src} for t in texts]}]}, ensure_ascii=False)
    kept = package.parse_options(reply, _asked(), _SRC)[supplement.open_key(_asked()[0].question)]
    assert sorted(o.text for o in kept) == sorted([texts[0], texts[2], texts[3]])


def test_the_options_step_asks_only_pm_decisions_before_build_that_are_not_external():
    s3 = FakeS3Store()
    reply = json.dumps({"questions": [{"id": "O-02", "options": [
        {"text": "7일", "source": "envision/prfaq-clarifying-questions.md Q2"},
        {"text": "30일", "source": "go-to-market/gtm-questions.md Q4"}]}]}, ensure_ascii=False)
    calls: list = []
    done = _run(_generate(s3, _RAISING_FILES, _writer(calls, doc=_BLANK, reply=_reply(), options=reply),
                          paths=list(_RAISING_FILES)))
    assert done.status == "ready" and done.steps[-1].status == "done"
    prompt = dict(calls)["options"]
    assert "- O-02:" in prompt and "- O-05:" in prompt
    # External checks · during-build · dev-team items get no options.
    assert "O-01:" not in prompt and "O-03:" not in prompt and "O-04:" not in prompt
    saved = _run(package.load_options(s3))
    assert sorted(o.text for o in saved[supplement.open_key("개인 링크의 유효 기간은?")]) == [
        "30일", "7일"]


# ---- open decisions from the previous version ----

def test_a_question_being_checked_goes_back_as_still_open():
    q = "전자 기록이 종이와 같은 증빙 효력을 갖는가?"
    record = supplement.Supplement(open_answers={supplement.open_key(q): supplement.OpenAnswer(
        question=q, pending_with="법무팀")})
    lab = package._labels("ko")
    candidates, closed = open_rows.collect(assess(A1, {}), record, {}, None, lab, {}, "decisions.md · 인계 시 보완(PM)")
    assert [(c.kind, c.question, c.checking) for c in candidates] == [("handoff", q, "확인 중: 법무팀")]
    # Even when the model skips it, the row stays — with the PM's words and who is checking it, blocking this build.
    [row] = open_rows.resolve({}, candidates, closed, {}, "", lab).rows
    assert (row.question, row.who, row.checking, row.blocks, row.how) == (
        q, "PM(외부 확인)", "확인 중: 법무팀", "이번 빌드", "외부 확인")
    assert "| 외부 확인 (확인 중: 법무팀) |" in open_rows.render(open_rows.Record(rows=[row]), lab)
    facts = _facts(package.build_prompt(language="ko", readiness=assess(A1, {}), record=record, sources={}))
    assert facts["PM answers given at handoff"] == []   # being checked is not an answer


def test_answers_to_open_decisions_go_back_into_the_next_version():
    known = supplement.OpenAnswer(question="자동 재알림 규칙", text="기한 2일 전, 1회, 문자")
    unknown = supplement.OpenAnswer(question="개인 링크 유효기간", unknown=True)
    record = supplement.Supplement(open_answers={
        supplement.open_key(known.question): known, supplement.open_key(unknown.question): unknown})
    facts = _facts(package.build_prompt(language="ko", readiness=assess(A1, {}), record=record,
                                        sources={}))
    assert {"question": "자동 재알림 규칙", "answer": "기한 2일 전, 1회, 문자"} in facts[
        "PM answers given at handoff"]
    candidates, _ = open_rows.collect(assess(A1, {}), record, {}, None, package._labels("ko"), {}, "x")
    assert [c.question for c in candidates] == ["개인 링크 유효기간"]


_LEGACY_PRD = """# 샘플몰 안전ON PRD

## 9. 열린 질문

| ID | 질문 | 답할 사람 | 시점 | 답이 나올 때까지 |
|---|---|---|---|---|
| O-01 | 증빙 기록의 보존 기간은 얼마인가? (R-08, C-05) | PM | 빌드 전 | — |
| O-02 | 개인 링크의 유효 기간은? (R-04) | PM | 빌드 전 | — |
| O-03 | 만족도 버튼의 형태는? (R-14) | PM | 빌드 중 | 바꿀 수 있게 둔다 |
| O-04 | 파일럿 개발 규모는? (C-08) | 개발팀 | 빌드 중 | 먼저 착수 |
"""


def test_rows_carry_over_by_key_and_leave_only_with_a_reason():
    """Carry-over was the model's job: copy last version's rows unless the material answers them. Observed (ws-o): rows that
    Discovery had decided all along survived version after version. Now code carries a quote-backed row while its quote is in
    the material, keeps its wording, and records why a row left — a vanished row is a finding only if no reason was recorded."""
    s3 = FakeS3Store()
    # An earlier layout's table is not carried: it was the model's open-ended search the candidates replace.
    _run(s3.put(package.PACKAGE_PREFIX + "PRD.md", _LEGACY_PRD))
    first = _run(_generate(s3, _RAISING_FILES, _writer(doc=_BLANK, reply=_reply()), paths=list(_RAISING_FILES)))
    assert first.carried == [] and _kinds(first.findings, "dropped") == []
    table = _run(package.load_open_record(s3))
    assert [r.question for r in table.rows][:2] == ["증빙 기록의 보존 기간은 얼마인가?", "개인 링크의 유효 기간은?"]

    # Next version: the model says nothing, yet every row is still there in the same words (now candidates of its own).
    # One was answered on the handoff tab, and one quote left the material.
    answered = "개인 링크의 유효 기간은?"
    _run(supplement.save(s3, supplement.Supplement(open_answers={
        supplement.open_key(answered): supplement.OpenAnswer(question=answered, text="7일")})))
    files = _RAISING_FILES | {D + "discovery-document.md": _RAISING_DOC.replace("아직 정하지 않음: 확인 문제의 통과 기준은?", "")}
    calls: list = []
    again = _run(_generate(s3, files, _writer(calls, doc=_BLANK, reply={}), paths=list(files)))
    assert "wording (keep it): 증빙 기록의 보존 기간은 얼마인가?" in dict(calls)["vision"]
    table = _run(package.load_open_record(s3))
    assert [r.question for r in table.rows] == [
        "증빙 기록의 보존 기간은 얼마인가?", "지원 외국어의 최종 목록은?", "파일럿 개발 규모는?"]
    assert {(c.question, c.reason) for c in table.closed} == {
        ("개인 링크의 유효 기간은?", "answered"), ("확인 문제의 통과 기준은?", "source_changed")}
    assert _kinds(again.findings, "dropped") == []


# ---- routes ----

@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("AIPDS_S3_BUCKET", "")
    s3 = FakeS3Store()
    monkeypatch.setattr(app_module, "s3_store_factory", lambda project_id: s3)
    # Prototype build trees — never the developer's own ~/aipds-protos.
    monkeypatch.setattr(app_module, "_proto_root", lambda: tmp_path)

    async def make(project_id):
        return Workspace(FakeRunner())
    monkeypatch.setattr(app_module, "make_workspace", make)
    writer = {"call": _writer()}
    monkeypatch.setattr(app_module, "handoff_writer_factory", lambda pid: writer["call"])
    with TestClient(app) as client:
        yield client, s3, writer


def _seed(client, pid, files, *, judged=True):
    """A project with these files. The package is built only after the PM's handoff judgment (routes/handoff), so a seeded
    project has one unless `judged` is False."""
    assert client.post("/projects", json={"project_id": pid}).status_code == 200
    ws = registry.get(pid)

    async def seed():
        for path, content in files.items():
            await ws.runner.write_file(path, content)
        if judged:
            s3 = app_module.s3_store_factory(pid)
            record = await supplement.load(s3)
            if record.gate is None:
                record.gate = supplement.Gate(decision="proceed", updated_at="2026-12-01T00:00:00Z")
                await supplement.save(s3, record)
    client.portal.call(seed)


def _wait_settled(client, pid):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        body = client.get(f"/projects/{pid}/handoff/package").json()
        if body["manifest"] and body["manifest"]["status"] != "generating":
            return body
        time.sleep(0.02)
    raise AssertionError("package never finished")


def test_route_generates_views_and_downloads(env):
    client, s3, _ = env
    files = ({p: f"# {p}\n" for p in B}
             | {D + "prototype/build-instructions.md": "Node.js + PostgreSQL\n",
                D + "envision/pain-point-questions.md": "# Q\n",
                D + "prototype/design-context.md": "# 색\n",
                "prototype/src/index.ts": "export {}\n"})
    _seed(client, "pkg-b", files)
    client.portal.call(s3.put_bytes, "uploads/ab12cd34/동의서.pdf", b"%PDF-1.7 bytes")

    r = client.post("/projects/pkg-b/handoff/package")
    assert r.status_code == 202 and r.json()["status"] == "generating"
    assert [s["status"] for s in r.json()["steps"]] == ["pending"] * len(package.STEPS)
    body = _wait_settled(client, "pkg-b")
    assert body["manifest"]["status"] == "ready"
    assert body["files"]["vision.md"].startswith("# 샘플몰 안전ON")
    assert body["stale"] == []

    r = client.get("/projects/pkg-b/handoff/package/archive")
    assert r.status_code == 200
    assert r.headers["content-disposition"] == 'attachment; filename="pkg-b-handoff.zip"'
    zf = zipfile.ZipFile(io.BytesIO(r.content))
    # Every entry sits under one folder named like the zip — whatever tool extracts it, the start prompt's
    # paths are right, and extracting into the project root does not let the package README overwrite the project's README.
    assert {n.split("/", 1)[0] for n in zf.namelist()} == {"pkg-b-handoff"}
    prompt = zf.read("pkg-b-handoff/start-prompt.md").decode()
    assert f"/aidlc {package.AIDLC_PLAN} \"./pkg-b-handoff/vision.md를 기준으로 이번 빌드를 구현한다." in prompt
    assert "./pkg-b-handoff/decisions.md" in prompt
    # The start prompt shown on screen points to the same folder.
    assert "./pkg-b-handoff/vision.md" in body["files"]["start-prompt.md"]
    names = [n.split("/", 1)[1] for n in zf.namelist()]
    assert {"README.md", "start-prompt.md", "project-rules.md", "vision.md", "increments.md", "decisions.md"} <= set(names)
    assert "./pkg-b-handoff/vision.md" in zf.read("pkg-b-handoff/project-rules.md").decode()
    assert package.TECH_ENV not in names
    assert "discovery/use-case-intake/use-cases.md" in names
    assert zf.read("pkg-b-handoff/uploads/ab12cd34/동의서.pdf") == b"%PDF-1.7 bytes"   # bytes unchanged
    # Question files, build instructions, design context, prototype source, the audit log, options, and previous-structure documents are excluded.
    assert not any(n.endswith(("-questions.md", "build-instructions.md", "design-context.md",
                               "audit.md")) or n.startswith("prototype/") for n in names)
    assert package.OPTIONS not in names and "PRD.md" not in names
    # No prototype was branded: no design folder, and nothing points at one.
    assert not any(n.startswith("design/") for n in names)
    assert "design/" not in zf.read("pkg-b-handoff/README.md").decode() and "design/" not in prompt


def test_a_skill_form_bundle_shows_in_the_tab_and_the_fixed_files_point_at_it(env, monkeypatch):
    """The tab showed only the package's own files, so the PM could not see the bundle before downloading. Its documents
    are listed now, and the start prompt, project rules and README on screen and in the zip name its files."""
    from aipds.handoff import skill_bundle
    client, s3, _ = env
    _seed(client, "pkg-skill", {p: f"# {p}\n" for p in B})
    bundle = {"skill/triage/SKILL.md": b"# triage\n", "skill/triage/scripts/score.py": b"print(1)\n",
              "mcp-spec.md": b"# spec\n", "fidelity.md": b"# fidelity\n"}

    async def fake(*args, **kwargs):
        return bundle
    monkeypatch.setattr(skill_bundle, "archive_entries", fake)
    client.post("/projects/pkg-skill/handoff/package")
    files = _wait_settled(client, "pkg-skill")["files"]
    assert files["mcp-spec.md"] == "# spec\n" and files["skill/triage/SKILL.md"] == "# triage\n"
    assert "skill/triage/scripts/score.py" not in files   # the tab renders Markdown; the script is in the zip
    assert "./pkg-skill-handoff/skill/" in files["start-prompt.md"]
    assert "./pkg-skill-handoff/mcp-spec.md" in files["project-rules.md"]
    assert "`mcp-spec.md`" in files["README.md"] and files["README.md"].count("## AI 도구 형태") == 1

    zf = zipfile.ZipFile(io.BytesIO(client.get("/projects/pkg-skill/handoff/package/archive").content))
    root = "pkg-skill-handoff/"
    assert zf.read(root + "skill/triage/scripts/score.py") == b"print(1)\n"
    for name in ("start-prompt.md", "project-rules.md", "README.md"):
        assert zf.read(root + name).decode() == files[name]


def test_the_bundle_folders_are_read_back_from_the_bundle():
    from aipds.routes import handoff as handoff_route
    assert handoff_route._skill_dirs({}) == []
    assert handoff_route._skill_dirs({"fidelity.md": b"", "skill/a/SKILL.md": b""}) == [""]
    assert handoff_route._skill_dirs({"b/fidelity.md": b"", "a/fidelity.md": b"", "a/mcp-spec.md": b""}) == ["a/", "b/"]
    # A prototype with no tool connection has no mcp-spec.md, and still counts.
    assert handoff_route._skill_dirs({"a/fidelity.md": b"", "b/fidelity.md": b"", "b/mcp-spec.md": b""}) == ["a/", "b/"]


def test_the_brand_guide_a_prototype_applied_goes_into_the_zip_as_reference(env, tmp_path):
    """The brand reached the prototype only through its build workspace (proto/design_sync), and the zip carried no prototype
    source. The guide goes in as reference for the team's technical environment document; the theme file does not."""
    client, s3, _ = env
    _seed(client, "pkg-brand", {p: f"# {p}\n" for p in B})
    tree = tmp_path / "pkg-brand" / "customer-inquiry-triage"
    tree.mkdir(parents=True)
    (tree / "DESIGN.md").write_text("# 브랜드\n여백을 넉넉히.\n", encoding="utf-8")
    (tree / "aipds-theme.css").write_text(":root { --primary: #0a5; }\n", encoding="utf-8")
    client.post("/projects/pkg-brand/handoff/package")
    body = _wait_settled(client, "pkg-brand")
    assert body["manifest"]["status"] == "ready"
    assert "design/" in body["files"]["README.md"] and "design/" not in body["files"]["start-prompt.md"]

    zf = zipfile.ZipFile(io.BytesIO(client.get("/projects/pkg-brand/handoff/package/archive").content))
    root = "pkg-brand-handoff/"
    assert zf.read(root + "design/DESIGN.md").decode() == "# 브랜드\n여백을 넉넉히.\n"
    assert root + "design/aipds-theme.css" not in zf.namelist()
    assert "design/" not in zf.read(root + "start-prompt.md").decode()
    assert "`design/`" in zf.read(root + "README.md").decode()
    # Still no prototype source.
    assert not any(n.startswith(root + "prototype") for n in zf.namelist())


def test_route_resumes_from_the_interrupted_step(env):
    client, s3, writer = env
    files = {p: f"# {p}\n" for p in B}
    _seed(client, "pkg-resume", files)
    client.portal.call(_interrupted_after_open_async, s3, files)
    body = client.get("/projects/pkg-resume/handoff/package").json()
    assert body["manifest"]["status"] == "interrupted" and body["resumable"]

    calls: list = []
    writer["call"] = _writer(calls)
    r = client.post("/projects/pkg-resume/handoff/package", json={"resume": True})
    assert [s["status"] for s in r.json()["steps"]] == ["done", "done", "pending"]
    assert _wait_settled(client, "pkg-resume")["manifest"]["status"] == "ready"
    assert [step for step, _ in calls] == ["options"]


def test_route_refuses_to_generate_without_a_spec(env):
    client, _, _ = env
    _seed(client, "pkg-empty", {D + "envision/pain-point-analysis.md": "# x\n"})
    r = client.post("/projects/pkg-empty/handoff/package")
    assert r.status_code == 409
    assert r.json()["detail"]["blockers"] == ["no_spec"]


def test_route_archive_is_404_before_a_package_exists(env):
    client, _, _ = env
    _seed(client, "pkg-none", {p: "# x\n" for p in B})
    assert client.get("/projects/pkg-none/handoff/package/archive").status_code == 404
    assert client.get("/projects/pkg-none/handoff/package").json()["manifest"] is None


def test_route_supplement_asks_the_open_pm_decisions_with_options(env):
    client, _, writer = env
    _seed(client, "pkg-open", _RAISING_FILES)
    assert client.get("/projects/pkg-open/handoff/supplement").json()["open_questions"] == []

    reply = json.dumps({"questions": [{"id": "O-02", "options": [
        {"text": "7일", "source": "envision/prfaq-clarifying-questions.md Q2"},
        {"text": "30일", "source": "go-to-market/gtm-questions.md Q4"}]}]}, ensure_ascii=False)
    writer["call"] = _writer(doc=_BLANK, reply=_reply(), options=reply)
    client.post("/projects/pkg-open/handoff/package")
    assert _wait_settled(client, "pkg-open")["manifest"]["status"] == "ready"

    body = client.get("/projects/pkg-open/handoff/supplement").json()
    assert body["has_package"]
    assert [(q["id"], q["external"], len(q["options"])) for q in body["open_questions"]] == [
        ("O-01", True, 0), ("O-02", False, 2), ("O-05", False, 0)]
    assert [(q["id"], bool(q["until"])) for q in body["open_deferred"]] == [("O-03", True)]

    asked = body["open_questions"]
    r = client.put("/projects/pkg-open/handoff/supplement", json={"open_answers": {
        asked[1]["key"]: {"question": asked[1]["question"], "text": "7일"}}})
    assert r.status_code == 200
    assert r.json()["open_questions"][1]["answer"]["text"] == "7일"
    # Answering makes the package stale — the next generation uses that answer.
    assert client.get("/projects/pkg-open/handoff/package").json()["supplement_changed"] is True


# ---- reset ----

def test_route_reset_wipes_the_package_the_old_prd_and_the_answers_but_not_discovery(env):
    """Regenerating carries over the previous version and the supplementary answers. Reset wipes both too and returns to the initial state."""
    client, s3, _ = env
    files = {p: f"# {p}\n" for p in B}
    _seed(client, "pkg-reset", files)
    client.post("/projects/pkg-reset/handoff/package")
    assert _wait_settled(client, "pkg-reset")["manifest"]["status"] == "ready"
    client.portal.call(s3.put, package.PACKAGE_PREFIX + "PRD.md", _LEGACY_PRD)
    q = "상담 이력의 보존 기간은?"
    r = client.put("/projects/pkg-reset/handoff/supplement", json={"open_answers": {
        supplement.open_key(q): {"question": q, "text": "3년"}}})
    assert r.status_code == 200

    r = client.delete("/projects/pkg-reset/handoff")
    assert r.status_code == 200 and r.json()["deleted"] >= 6
    assert not [k for k in s3.blobs if k.startswith(package.HANDOFF_PREFIX)]
    assert client.get("/projects/pkg-reset/handoff/package").json()["manifest"] is None
    body = client.get("/projects/pkg-reset/handoff/supplement").json()
    assert body["has_package"] is False and body["open_answered"] == []
    # Discovery artifacts are untouched.
    ws = registry.get("pkg-reset")
    assert client.portal.call(ws.runner.read_file, B[0]) == files[B[0]]

    # The judgment went with the answers: the package is not built again until the PM judges the handoff.
    assert client.post("/projects/pkg-reset/handoff/package").json()["detail"] == "judgment_needed"
    assert client.put("/projects/pkg-reset/handoff/supplement",
                      json={"open_answers": {}, "gate": {"decision": "proceed"}}).status_code == 200
    # The next generation has no previous version to carry over.
    calls: list = []
    env[2]["call"] = _writer(calls)
    assert client.post("/projects/pkg-reset/handoff/package").status_code == 202
    _wait_settled(client, "pkg-reset")
    assert "open decisions in the previous version" not in _facts(dict(calls)["vision"])


def test_route_reset_is_refused_while_generating(env, monkeypatch):
    client, s3, _ = env
    _seed(client, "pkg-busy", {p: f"# {p}\n" for p in B})
    client.portal.call(s3.put, package.PACKAGE_PREFIX + "vision.md", _OPEN)
    monkeypatch.setattr(package.jobs, "running", lambda pid: True)
    assert client.delete("/projects/pkg-busy/handoff").status_code == 409
    assert package.PACKAGE_PREFIX + "vision.md" in s3.blobs


def test_the_project_rules_carry_the_package_rules_in_the_rule_shape():
    """The first request is one chat message, while AI-DLC reads every rule file whole at each stage's start — the rules go
    where every stage reads them. The shape is the seeded project.md's (`- NEVER`/`- ALWAYS` list items, one per line,
    under its two headings), which Practices Discovery appends to. Rules about what to build only: technology is the team's
    document."""
    for language in ("ko", "en"):
        text = package.project_rules(language, "x-handoff")
        assert "{root}" not in text and "./x-handoff/vision.md" in text
        forbidden = text.split("## Forbidden\n")[1].split("## Mandated")[0]
        mandated = text.split("## Mandated\n")[1]
        rules = [l for l in (forbidden + mandated).splitlines() if l.strip()]
        assert all(l.startswith(("- NEVER ", "- ALWAYS ")) and l.endswith("(handoff)") for l in rules)
        assert sum(l.startswith("- NEVER ") for l in rules) == forbidden.count("NEVER ") == 5
        assert all(l.startswith("- NEVER ") for l in forbidden.splitlines() if l.strip())
        assert all(l.startswith("- ALWAYS ") for l in mandated.splitlines() if l.strip())
        assert "./x-handoff/technical-environment.md" in mandated
        # The package's own rule checks (technology words) hold for the rules too.
        assert not [f for f in package.lint(text, language=language) if f.kind == "tech"]
        # The start request asks for them before the run reaches Requirements Analysis, and the note says why.
        v2 = package.start_prompt(language, "x-handoff").split("## AI-DLC v1")[0]
        requests = re.findall(r"```text\n(.+?)\n```", v2, re.DOTALL)
        # The space's memory keeps them for the increments that follow.
        assert all("./x-handoff/project-rules.md" in r and "memory/project.md" in r for r in requests[:2])
        assert "memory/project.md" not in requests[2]
        assert "/aidlc --resume" in v2
    assert "누가 언제 확인했는지와 함께" in package.project_rules("ko", "x")
    assert "who confirmed it and when" in package.project_rules("en", "x")


def test_a_skill_form_prototype_puts_its_bundle_in_the_requests_and_the_rules():
    """The bundle sat in the zip with only a README line: the pasted request and the rule files named none of it, and the
    package's own rule against integrations nobody asked for read against connecting the validated tools. The skills are
    validated material for Requirements Analysis, not a release — upstream, a prototype is not production code."""
    for language in ("ko", "en"):
        plain_prompt, plain_rules = package.start_prompt(language, "x-handoff"), package.project_rules(language, "x-handoff")
        assert "skill/" not in plain_prompt + plain_rules and "mcp-spec.md" not in plain_prompt + plain_rules
        assert "mcp-spec.md" not in package.readme(language)

        prompt = package.start_prompt(language, "x-handoff", [""])
        requests = re.findall(r"```text\n(.+?)\n```", prompt, re.DOTALL)
        assert len(requests) == 6
        assert all("./x-handoff/skill/" in r and "./x-handoff/mcp-spec.md" in r and "./x-handoff/fidelity.md" in r
                   and "./x-handoff/record-rules.md" in r for r in requests)

        rules = package.project_rules(language, "x-handoff", [""])
        forbidden = rules.split("## Forbidden\n")[1].split("## Mandated")[0]
        mandated = rules.split("## Mandated\n")[1]
        lines = [l for l in (forbidden + mandated).splitlines() if l.strip()]
        assert all(l.startswith(("- NEVER ", "- ALWAYS ")) and l.endswith("(handoff)") for l in lines)
        assert forbidden.count("NEVER ") == 8 and "./x-handoff/skill/" in forbidden
        assert "./x-handoff/mcp-spec.md" in mandated and "./x-handoff/record-rules.md" in mandated
        assert plain_rules.split("## Mandated\n")[1].strip() in mandated
        assert not [f for f in package.lint(rules, language=language) if f.kind == "tech"]

        readme = package.readme(language, skill_dirs=[""])
        assert "`mcp-spec.md`" in readme and "`fidelity.md`" in readme and "`skill/`" in readme

    # Several prototypes: a folder each, named where the rule lines can see it (each line is copied on its own).
    rules = package.project_rules("ko", "x-handoff", ["a/", "b/"])
    assert "./x-handoff/<폴더>/skill/" in rules
    assert len([l for l in rules.splitlines() if "`a`, `b`" in l and l.startswith("- NEVER ")]) == 1
    assert "`a`, `b`" in package.start_prompt("en", "x-handoff", ["a/", "b/"])
    assert "`a/`, `b/`" in package.readme("ko", skill_dirs=["a/", "b/"])


def test_the_team_technical_document_lives_in_the_package_folder_and_survives_a_new_version():
    """The team puts its technical environment document in the unpacked folder. The package never ships a file by that
    name, so a new version unpacked over the folder does not overwrite it."""
    assert package.TECH_ENV not in package.FILES + (package.OPTIONS,)
    for language in ("ko", "en"):
        prompt = package.start_prompt(language, "x-handoff")
        assert "./technical-environment.md" not in prompt.replace("./x-handoff/technical-environment.md", "")
        assert "`x-handoff/`" in prompt
        assert "`technical-environment.md`" in package.readme(language)


def test_a_package_built_before_the_project_rules_gets_them_with_its_start_prompt(env):
    """The start prompt is rewritten on every read and asks for `project-rules.md`, so a package whose manifest predates the
    file gets it too — otherwise the pasted request would point at a file the zip does not hold."""
    from aipds.routes import handoff as handoff_route
    files = {"start-prompt.md": "old", "vision.md": "# v"}
    handoff_route._fresh_fixed_files("ws-old", files, design=False)
    assert files["project-rules.md"] == package.project_rules(app_module.project_language("ws-old"), "ws-old-handoff")
    assert "./ws-old-handoff/project-rules.md" in files["start-prompt.md"]


def test_the_zip_and_its_folder_share_one_name():
    """The zip name, the folder inside it, and the start prompt's paths come from one function. An imported
    project's id may not follow the creation screen's rule (Latin letters, digits, _, -)."""
    assert package.archive_folder("sample-mall") == "sample-mall-handoff"
    assert package.archive_folder("안전 프로젝트") == "project-handoff"
    assert package.archive_folder("ws_a.v2 (copy)") == "ws_a.v2-copy-handoff"
    assert "./ws-x-handoff/vision.md" in package.start_prompt("en", package.archive_folder("ws-x"))


# ---- spec reconciliation: vision receives only the fact and raises it as an open question ----

def test_an_unreconciled_spec_reaches_the_vision_as_a_fact_and_a_rule():
    from aipds.handoff import package
    from aipds.handoff.readiness import assess
    d = "aiplc-docs/discovery/"
    history = d + "prototype/change-history.md"
    paths = [d + "prototype/prototype-spec.md", history]
    stale = assess(paths, {history: "# 수정 이력\n\n## 2026-10-12 09:00 UTC · gen 1\n\n최초 빌드\n\n## 2026-10-13 16:27 UTC · gen 2\n\n검색 제거\n"})
    fresh = assess([d + "prototype/prototype-spec.md"], {})

    [proto] = stale.prototypes
    fact = package._reconcile_fact(proto)
    assert fact["spec reflects every change made after approval"] is False
    assert fact["change history"] == "prototype/change-history.md"
    assert package._reconcile_fact(fresh.prototypes[0]) == {}

    # The fact's name and the rule that reads it must use the same words for the model to connect them.
    prompt = package.build_prompt(language="ko", readiness=stale,
                                  record=supplement.Supplement(), sources={})
    assert '"spec reflects every change made after approval"' in prompt
    assert "does not reflect every change made after approval" in _flat(prompt)


def test_the_readme_names_spec_as_built_as_the_spec_of_record():
    from aipds.handoff import package
    for text in package._README.values():
        assert "spec-as-built.md" in text
        assert "change-history.md" in text


# ---- vision's material is what the package holds ----

_QFILE = D + "use-case-intake/use-case-intake-questions.md"


def test_vision_reads_the_shipped_originals_and_the_ledger_but_not_the_question_files():
    """Observed (ws-o): with question files in the material but not in the zip, 57 of vision.md's 133 citations named
    files the package did not contain. Putting the question files back is not the fix (ws-g: 15 of 26 originals were
    question files) — the material is made the same set as the zip. Options never reach the package, so they still read them."""
    s3 = FakeS3Store()
    files = {p: f"# {p}\n" for p in B} | {_QFILE: QUESTIONS}
    calls: list = []
    done = _run(_generate(s3, files, _writer(calls)))
    prompts = dict(calls)
    vision, options = prompts["vision"], prompts["options"]
    assert f"<<<FILE {package.LEDGER}>>>" in vision
    assert f"<<<FILE {_QFILE}>>>" not in vision and f"<<<FILE {_QFILE}>>>" in options
    shipped = [p for p in package.select_sources(B) if package.shipped(p)]
    assert all(f"<<<FILE {p}>>>" in vision for p in shipped)
    # The ledger in the material is the ledger in the package.
    ledger = s3.blobs[package.PACKAGE_PREFIX + package.LEDGER]
    assert ledger in vision and "use-case-intake/use-case-intake-questions.md Q1" in ledger
    # The digests that decide staleness still cover every original read, question files included.
    assert _QFILE in done.sources


def test_the_ledger_follows_the_discovery_document_in_loading_order():
    sources = {D + "prioritization/ranking.md": "r", _QFILE: "q",
               D + "discovery-document.md": "d", D + "use-case-intake/use-cases.md": "u"}
    assert list(package.vision_material(sources, "L")) == [
        D + "discovery-document.md", package.LEDGER, D + "use-case-intake/use-cases.md",
        D + "prioritization/ranking.md"]


def test_facts_name_only_what_the_package_holds():
    """A fact that names a file becomes a citation of it — a questionnaire (left out of the zip) is not given as a validation
    record. Who decided what is not a fact either: the ledger says it, and code marks the lines."""
    state = assess(B + [_QFILE], {_QFILE: QUESTIONS})
    facts = _facts(package.build_prompt(language="ko", readiness=state,
                                        record=supplement.Supplement(), sources={}))
    assert set(facts) == {"topics the source material does not cover", "prototypes", "PM answers given at handoff",
                          "PM's handoff judgment", "PM's review of the increment plan", "product context",
                          "facts the PM said are needed only before release, not before this build"}
    records = {p["spec"].split("/")[1]: p["validation records"] for p in facts["prototypes"]}
    assert records == {"customer-inquiry-triage": [], "flight-disruption-notice": ["validation-plan.md"]}


def test_a_citation_outside_the_package_is_flagged():
    known = [D + "discovery-document.md", package.LEDGER]
    doc = _vision(_OPEN.split("## 질문\n", 1)[1].split("## 쓰지 말 것", 1)[0]).replace(
        "[discovery-document.md · Press Release]",
        "[go-to-market/gtm-questions.md · Q13] [prototype/validation-results.md · 결과]")
    found = _kinds(package.lint(doc, sources=known + [D + "use-case-intake/use-cases.md",
                                                      D + "validation-plan.md"]), "citation")
    assert [term for _, term in found] == ["go-to-market/gtm-questions.md",
                                           "prototype/validation-results.md"]
    # A ledger row reference names a row, not a file; it resolves when the ledger is in the package.
    row = "[decisions.md · go-to-market/gtm-questions.md Q13]"
    assert package._unresolved(f"값 {row}", {package.LEDGER}) == []
    assert package._unresolved(f"값 {row}", {"discovery-document.md"}) == ["decisions.md"]
    # A path in the heading after "·" is the original's words, not the cited file — observed: a shipped file whose
    # heading names a question file the package leaves out.
    heading = "[prototype/validation-results.md · 사용자 확인 (2026-12-01, `validation-results-questions.md`)]"
    assert package._unresolved(f"값 {heading}", {"prototype/validation-results.md"}) == []
    # Several citations in one bracket: each cited file is checked.
    both = "[discovery-document.md · 출시 계획; prototype/validation-plan.md · 범위, go-to-market/gtm.md · Q1]"
    assert package._unresolved(both, {"discovery-document.md"}) == [
        "prototype/validation-plan.md", "go-to-market/gtm.md"]
    # Nothing to check against without the loaded set.
    assert package._unresolved("[x.md · y]", set()) == []


def test_the_start_prompt_and_readme_ask_for_who_confirmed_an_external_fact_and_when():
    """Observed (ws-o): the development harness took "confirmed — all allowed" for a legal question with no one and no date
    behind it, and turned the features it gated on by default. The rule goes where every harness reads it."""
    ko = package.start_prompt("ko", "x-handoff")
    en = package.start_prompt("en", "x-handoff")
    assert ko.count("누가 언제 확인했는지까지") == 6 and en.count("who confirmed it and when") == 6
    assert "누가 언제 확인했는지와 함께" in package._README["ko"]
    assert "who confirmed it and when" in package._README["en"]


def test_both_requests_start_the_classic_plan_at_minimal_depth_on_the_document():
    """The requests used to run the composer, which picks again on every run: five teams starting the same package got
    different plans. A stock scope is created as it is, so the same package yields the same plan; `classic` skips the
    Ideation stages the package answers. Each request carries the flags right after `/aidlc` — the engine reads them from
    there — and quotes the rest; the request names the document's parts to follow, and the before-build questions are asked
    where the run starts. The release the requests were checked against is named, for the next version to be checked."""
    for language, starts_at, parts in (("ko", "요구사항 분석 단계에서", "그대로 따"),
                                       ("en", "in Requirements Analysis", "as written")):
        v2 = package.start_prompt(language, "x-handoff").split("## AI-DLC v1")[0]
        requests = re.findall(r"```text\n(.+?)\n```", v2, re.DOTALL)
        assert len(requests) == 3
        assert all(r.startswith(f'/aidlc {package.AIDLC_PLAN} "') for r in requests)
        assert all(r.endswith('"') and r.count('"') == 2 for r in requests)
        lab = package._labels(language)
        assert all("./x-handoff/vision.md" in r and starts_at in r and parts in r for r in requests)
        assert all(lab["spec"]["done"] in r and lab["spec"]["process"] in r for r in requests[:2])
        # The third adds an increment to the code the earlier builds left, asking that increment's questions.
        assert "./x-handoff/increments.md" in requests[2] and lab["blocks"]["increment"] + ": <" in requests[2]
        assert v2.count(package.AIDLC_PLAN) == 4
        assert f"AI-DLC {package.AIDLC_VERIFIED}" in v2
    assert package.AIDLC_PLAN == "--scope classic --depth minimal --test-strategy minimal"


def test_v1_requests_start_with_its_phrase_and_carry_no_v2_plan():
    """Some teams still run AI-DLC v1, which has no `/aidlc` command and none of the stages the v2 plan skips. Its section
    comes after v2's — the screen's copy button finds each by its heading — with the same paths and the same rules for the
    Open Questions."""
    for language, starts_at in (("ko", "요구사항 분석 단계에서"), ("en", "in Requirements Analysis")):
        text = package.start_prompt(language, "x-handoff")
        assert text.index("## AI-DLC v2") < text.index("## AI-DLC v1")
        v1 = text.split("## AI-DLC v1")[1]
        requests = re.findall(r"```text\n(.+?)\n```", v1, re.DOTALL)
        assert len(requests) == 3
        assert all(r.startswith(f"{package.AIDLC_V1} ") and "./x-handoff/vision.md" in r for r in requests)
        assert all(starts_at in r and "/aidlc" not in r and "--skip" not in r for r in requests)
        assert "./x-handoff/technical-environment.md" in requests[1]
        assert "technical-environment.md" not in requests[0]
        assert all("./x-handoff/project-rules.md" in r and "memory/project.md" not in r for r in requests[:2])
        assert "./x-handoff/increments.md" in requests[2]


# ---- decisions are the PM's; estimates stay estimates ----

_ESTIMATED = D + "use-case-intake/use-cases.md"


def test_the_supplement_no_longer_asks_the_pm_to_confirm_their_own_answers(env):
    """Every Discovery answer is the PM's pick — the form preselects nothing. The tab used to list the ones that matched the
    AI's marked option for the PM to confirm again."""
    client, _, writer = env
    _seed(client, "pkg-pm", {p: f"# {p}\n" for p in B} | {_QFILE: QUESTIONS})
    writer["call"] = _writer()
    client.post("/projects/pkg-pm/handoff/package")
    assert _wait_settled(client, "pkg-pm")["manifest"]["status"] == "ready"
    body = client.get("/projects/pkg-pm/handoff/supplement").json()
    assert "confirmations" not in body
    package_view = client.get("/projects/pkg-pm/handoff/package").json()
    for name in ("vision.md", "README.md", "start-prompt.md", "decisions.md"):
        assert "AI 제안" not in package_view["files"][name], name


def test_an_estimate_the_cited_original_marks_keeps_its_mark_in_the_vision():
    s3 = FakeS3Store()
    files = {p: f"# {p}\n" for p in B} | {
        _ESTIMATED: "# 활용 사례\n\n## 대상\n\n- 담당자 21명이 연 약 1,584시간(담당자 추정)을 서명 수합에 쓴다.\n"}
    doc = _OPEN.replace("| 지점 담당자 | 21명 | 누락자 추적 [use-case-intake/use-cases.md · 대상] |",
                        "| 지점 담당자 | 21명, 연 약 1,584시간 | 누락자 추적 [use-case-intake/use-cases.md · 대상] |")
    _run(_generate(s3, files, _writer(doc=doc)))
    vision = s3.blobs[package.PACKAGE_PREFIX + package.VISION]
    assert "| 지점 담당자 | 21명, 연 약 1,584시간 (추정) | 누락자 추적" in vision


# ---- open questions ask only what Discovery left open ----

def test_the_prompt_does_not_reopen_what_discovery_decided():
    """Observed (ws-o): 18 questions reached the PM on the handoff tab, and 7 were already decided in Discovery — an
    approved spec's rule asked "do we adopt it?", a definition the Discovery document wrote, values the PM had
    accepted, a launch scope the press release went beyond."""
    prompt = _flat(package.build_prompt(language="ko", readiness=assess(B, {}),
                                        record=supplement.Supplement(), sources={}))
    # What counts as decided: the Discovery document, the approved spec of record, the PM's answer in the ledger.
    assert "A decision is already made when the Discovery document states it" in prompt
    assert "spec of record" in prompt and "the decision ledger records the PM's answer to it" in prompt
    assert "Do not ask whether to confirm what one of them states" in prompt
    # Closing needs a reason code can check; new questions need a quoted passage.
    assert '"decided": made, by the test above. "by" cites what makes it' in prompt
    assert "or the question is dropped" in prompt
    # The press release is the finished product; the launch plan, decided last, sets the release.
    assert "a press release describes the finished product, not the release" in prompt
    assert "so it stands over an earlier part" in prompt
    assert "keeps the name the material gives it" in prompt
    # Every ledger decision is the PM's; an estimate stays an estimate.
    assert "every decision in the ledger is the PM's" in prompt and "AI suggestion" not in prompt
    assert "A value the material marks as an estimate or an assumption keeps that mark" in prompt


def test_a_kept_product_name_is_not_taken_for_an_internal_number():
    """Observed (ws-o): with the tool the team records in kept by name, "M365" was flagged 14 times as if it were H3 or P1."""
    doc = _vision(_OPEN.split("## 질문\n", 1)[1].split("## 쓰지 말 것", 1)[0]).replace(
        "모든 안전 서류가 전자로 남는다.", "M365 기록을 대신하고 H3 가설을 검증한다.")
    assert [term for _, term in _kinds(package.lint(doc), "internal")] == ["H3"]


# ---- rewriting flagged lines ----

#: A body whose source spec refers to its requirements by number — the number leaks into the body.
_LEAKY = _OPEN.replace(
    "| 발송 | 대상 지정 후 발송 | 첫 사용 장면 [discovery-document.md · Launch Plan] |",
    "| 발송 | 대상 지정 후 발송(R2) | 첫 사용 장면 [discovery-document.md · Launch Plan] |").replace(
    "모든 안전 서류가 전자로 남는다. [discovery-document.md · Positioning]",
    "모든 안전 서류를 쉽게 전자로 남긴다. [discovery-document.md · Positioning]")
_SPEC = "# 명세\n\n- R2: 지점 담당자가 대상자 명단을 올려 서명 요청을 보낸다.\n"


def _line_of(doc: str, text: str) -> int:
    return next(n for n, line in enumerate(doc.splitlines(), start=1) if text in line)


def test_the_rewrite_prompt_carries_what_an_internal_number_means():
    flagged = package._rewritable(_LEAKY, package._labels("ko"))
    assert sorted(f.term for found in flagged.values() for f in found) == ["R2", "쉽게"]
    prompt = package.build_rewrite_prompt(language="ko", doc=_LEAKY, flagged=flagged,
                                          sources={D + "prototype/spec-as-built.md": _SPEC})
    assert "prototype/spec-as-built.md: - R2: 지점 담당자가 대상자 명단을 올려 서명 요청을 보낸다." in prompt
    assert f"line {_line_of(_LEAKY, '(R2)')}:" in prompt


def test_open_question_rows_are_not_sent_for_rewriting():
    """Code renders the table from the record, and a question's wording is the key its answer is kept under."""
    doc = _vision("""| ID | 질문 | 막는 것 | 답하는 방법 | 그동안 | 기본값과 다르면 | 근거 |
|---|---|---|---|---|---|---|
| O-01 | R2의 보존 기간은? | 이번 빌드 | PM 결정 | — | 재설계 | use-case-intake/use-cases.md |
""")
    assert package._rewritable(doc, package._labels("ko")) == {}


def test_a_rewritten_line_is_taken_only_if_it_keeps_its_shape_and_citations():
    flagged = package._rewritable(_LEAKY, package._labels("ko"))
    row, vision = _line_of(_LEAKY, "(R2)"), _line_of(_LEAKY, "쉽게")
    reply = json.dumps({"lines": [
        # Fixed and shaped as before: taken.
        {"line": row, "text": "| 발송 | 대상자 명단을 올려 서명 요청 발송 | 첫 사용 장면 [discovery-document.md · Launch Plan] |"},
        # Dropped its citation: refused.
        {"line": vision, "text": "모든 안전 서류를 지점 담당자가 전자로 남긴다."},
        # Not flagged: refused.
        {"line": 1, "text": "# 다른 제목"},
    ]}, ensure_ascii=False)
    doc, accepted = package.apply_rewrites(_LEAKY, reply, flagged)
    assert accepted == 1
    lines = doc.splitlines()
    assert lines[row - 1].endswith("대상자 명단을 올려 서명 요청 발송 | 첫 사용 장면 [discovery-document.md · Launch Plan] |")
    assert lines[vision - 1] == _LEAKY.splitlines()[vision - 1]
    assert lines[0] == _LEAKY.splitlines()[0]


def test_a_row_that_loses_a_cell_or_keeps_the_word_is_refused():
    flagged = package._rewritable(_LEAKY, package._labels("ko"))
    row = _line_of(_LEAKY, "(R2)")
    for text in ("| 발송 | 첫 사용 장면 [discovery-document.md · Launch Plan] |",
                 "| 발송 | 대상 지정 후 발송 R2 | 첫 사용 장면 [discovery-document.md · Launch Plan] |"):
        reply = json.dumps({"lines": [{"line": row, "text": text}]}, ensure_ascii=False)
        assert package.apply_rewrites(_LEAKY, reply, flagged) == (_LEAKY, 0)


def test_generation_rewrites_flagged_lines_before_checking():
    s3 = FakeS3Store()
    files = {p: f"# {p}\n" for p in B}
    files[D + "prototypes/customer-inquiry-triage/PROTOTYPE-customer-inquiry-triage.md"] = _SPEC
    prompts: list[str] = []

    async def call(prompt, progress=None):
        step = _step_of(prompt)
        prompts.append(step)
        if step == "rewrite":
            row = _line_of(_LEAKY, "(R2)")
            return json.dumps({"lines": [{"line": row, "text": _LEAKY.splitlines()[row - 1].replace("(R2)", " — 명단 업로드")}]},
                              ensure_ascii=False)
        if step == "options":
            return '{"questions": []}'
        if step == "increments":
            return _INC
        return _LEAKY

    manifest = _run(_generate(s3, files, call))
    assert prompts[:2] == ["vision", "rewrite"]
    vision = _run(s3.get(package.PACKAGE_PREFIX + package.VISION))
    assert "(R2)" not in vision and "명단 업로드" in vision
    # The line the rewrite did not fix is still surfaced.
    assert [f.term for f in manifest.findings if f.kind in ("internal", "vague")] == ["쉽게"]


def test_a_failed_rewrite_keeps_the_document_as_written():
    s3 = FakeS3Store()
    files = {p: f"# {p}\n" for p in B}

    async def call(prompt, progress=None):
        step = _step_of(prompt)
        if step == "rewrite":
            raise RuntimeError("throttled")
        if step == "increments":
            return _INC
        return '{"questions": []}' if step == "options" else _LEAKY

    manifest = _run(_generate(s3, files, call))
    assert manifest.status == "ready"
    assert "(R2)" in _run(s3.get(package.PACKAGE_PREFIX + package.VISION))
    assert sorted(f.term for f in manifest.findings if f.kind in ("internal", "vague")) == ["R2", "쉽게"]


# ---- numbered question rounds and backup copies ----

@pytest.mark.parametrize("path, read, ships", [
    (D + "prototype/spec-as-built-questions-2.md", True, False),     # a further round: the ledger's, not an original
    (D + "envision/envision-approval-questions-3.md", True, False),
    (D + "prototype/validation-results.backup.2026-10-23T0050Z.md", False, False),   # an agent's copy before rewriting
    (D + "prototype/validation-results.bak.md", False, False),
    (D + "prototype/validation-results.md", True, True),
    (D + "go-to-market/backup-plan.md", True, True),                  # a real document about backups
    (D + "prototype/questions-overview.md", True, True),
])
def test_numbered_question_rounds_and_backup_copies_stay_out_of_the_zip(path, read, ships):
    """Observed (a workshop run): `spec-as-built-questions-2.md` and `validation-results.backup….md` went into the zip and the
    vision material as originals, and the numbered round's answers missed the decision ledger."""
    assert (path in package.select_sources([path])) is read
    assert package.shipped(path) is ships


def test_a_numbered_round_is_in_the_ledger_and_the_decision_list():
    numbered = D + "use-case-intake/use-case-intake-questions-2.md"
    contents = {numbered: QUESTIONS}
    text = ledger.build(contents, supplement.Supplement(), "ko")
    assert "use-case-intake/use-case-intake-questions-2.md Q1" in text
    assert {d.file for d in ledger.decisions(contents)} == {numbered}
    # A citation of the round resolves to its rows.
    assert open_rows._refs("[decisions.md · use-case-intake/use-case-intake-questions-2.md Q1, Q3]") == [
        ("use-case-intake/use-case-intake-questions-2.md", 1), ("use-case-intake/use-case-intake-questions-2.md", 3)]


def test_question_files_at_the_docs_root_are_read_for_the_ledger_but_other_root_files_are_not():
    paths = ["aiplc-docs/envision-approval-questions.md", "aiplc-docs/envision-approval-questions-2.md",
             "aiplc-docs/audit.md", "aiplc-docs/aiplc-state.md", "aiplc-docs/notes.md"]
    assert sorted(package.select_sources(paths)) == [
        "aiplc-docs/envision-approval-questions-2.md", "aiplc-docs/envision-approval-questions.md"]
    assert not any(package.shipped(p) for p in paths)


@pytest.mark.parametrize("name, backup", [
    ("validation-results.backup.2026-10-23T0050Z.md", True), ("validation-results.bak.md", True),
    ("validation-results.backup-2.md", True), ("validation-results.orig.md", True), ("Spec.BAK.md", True),
    ("validation-results.md", False), ("backup-plan.md", False), ("bakery-survey.md", False),
    ("rollback.backups.md", False), ("origin-story.md", False),
])
def test_backup_copies_are_told_by_the_parts_of_their_name(name, backup):
    assert package._is_backup(D + "prototype/" + name) is backup


def test_telling_a_backup_takes_linear_time_on_a_hostile_name():
    """CodeQL py/polynomial-redos: the regular expression this replaced backtracked polynomially on `.bak-` repeated, and the
    revise route passes a path from the request body to it."""
    hostile = D + ".bak-" * 50_000 + "x"
    started = time.monotonic()
    assert package._is_backup(hostile) is True
    assert package.select_sources([hostile]) == [] and package.shipped(hostile) is False
    assert time.monotonic() - started < 1.0


# ---- a rebuild edits the last version; go-to-market targets left out go back in ----

def test_a_rebuild_edits_the_last_version_and_can_be_asked_to_write_anew():
    """Observed: regenerating anew kept 6–8% of the lines with nothing changed; editing the last version kept 98–100%."""
    s3 = FakeS3Store()
    files = {p: f"# {p}\n" for p in B}
    first: list = []
    assert _run(_generate(s3, files, _writer(first))).edited is False
    assert "## The previous version" not in dict(first)["vision"]
    again: list = []
    done = _run(_generate(s3, files, _writer(again)))
    vision = dict(again)["vision"]
    assert done.edited is True and "## The previous version" in vision
    assert "Nothing in the material changed" in vision
    # The last version goes without the question table — code renders it from its record.
    previous = vision.split("<<<PREVIOUS vision.md>>>", 1)[1]
    assert "## 질문" in previous and "상담 이력의 보존 기간은?" not in previous
    anew: list = []
    assert _run(_generate(s3, files, _writer(anew), fresh=True)).edited is False
    assert "## The previous version" not in dict(anew)["vision"]


def test_an_answer_given_at_handoff_reaches_the_edit_as_a_ledger_line():
    s3 = FakeS3Store()
    files = {p: f"# {p}\n" for p in B}
    _run(_generate(s3, files, _writer()))
    question = "상담 이력의 보존 기간은?"
    _run(supplement.save(s3, supplement.Supplement(open_answers={supplement.open_key(question): supplement.OpenAnswer(
        question=question, text="3년", updated_at="2026-11-07T00:00:00Z")})))
    calls: list = []
    _run(_generate(s3, files, _writer(calls)))
    vision = dict(calls)["vision"]
    assert "<<<CHANGED decisions.md>>>" in vision and "+| 상담 이력의 보존 기간은? | 3년 |" in vision


def test_a_go_to_market_target_the_package_left_out_goes_into_the_increments():
    """The release criteria are increments.md's: a target neither document carries goes there."""
    s3 = FakeS3Store()
    files = {p: f"# {p}\n" for p in B} | {D + "discovery-document.md": (
        "# Discovery\n\n# Part 3: Go-to-Market\n\n## 단계별 성공 기준\n\n| 시점 | 기준 |\n|---|---|\n"
        "| 30일 | 완료율 유지 |\n")}
    row = "| 오픈 30일 완료율 | 유지 | 1차 빌드 | [discovery-document.md · 단계별 성공 기준] |"
    after = next(n for n, line in enumerate(_INC.splitlines(), 1) if line.startswith("| 완료율"))
    calls: list = []
    _run(_generate(s3, files, _writer(calls, fill_reply=json.dumps(
        {"items": [{"id": "G1", "action": "add", "after": after, "text": row}]}, ensure_ascii=False))))
    steps = [step for step, _ in calls]
    assert steps.index("increments") < steps.index("fill")
    assert "increments.md below" in dict(calls)["fill"]
    increments = s3.blobs[package.PACKAGE_PREFIX + package.INCREMENTS]
    assert row in increments and increments.index("| 완료율") < increments.index(row)
    assert row not in s3.blobs[package.PACKAGE_PREFIX + package.VISION]


def test_a_failed_fill_keeps_the_document_as_written():
    s3 = FakeS3Store()
    files = {p: f"# {p}\n" for p in B} | {D + "discovery-document.md": (
        "# D\n\n# Part 3: Go-to-Market\n\n## 기준\n\n- 30일 유지\n")}
    done = _run(_generate(s3, files, _writer(fill_reply="할 수 없습니다")))
    assert done.status == "ready"
    assert s3.blobs[package.PACKAGE_PREFIX + package.INCREMENTS].startswith("# 샘플몰 안전ON — 증분 목록")


def test_resetting_clears_what_the_next_edit_would_read(env):
    client, s3, writer = env
    _seed(client, "pkg-reset-basis", {p: f"# {p}\n" for p in B})
    client.post("/projects/pkg-reset-basis/handoff/package", json={"fresh": True})
    assert _wait_settled(client, "pkg-reset-basis")["manifest"]["status"] == "ready"
    assert "handoff/basis.json" in s3.blobs and any(k.startswith("handoff/material/") for k in s3.blobs)
    client.delete("/projects/pkg-reset-basis/handoff")
    assert not any(k.startswith(("handoff/basis.json", "handoff/material/")) for k in s3.blobs)


# ---- skill-form bundle (handoff/skill_bundle.py) ----

def _archive(client, pid):
    zf = zipfile.ZipFile(io.BytesIO(client.get(f"/projects/{pid}/handoff/package/archive").content))
    return {n: zf.read(n) for n in zf.namelist()}


def test_app_form_packages_are_byte_for_byte_unchanged(env, tmp_path, monkeypatch):
    """No decision and an explicit `app` decision both give exactly the package the code without
    skill bundles gives: same entries, same bytes."""
    import aipds.routes.handoff as handoff_routes
    client, s3, _ = env
    _seed(client, "pkg-app", {p: f"# {p}\n" for p in B})
    slug = "customer-inquiry-triage"
    client.post("/projects/pkg-app/handoff/package")
    assert _wait_settled(client, "pkg-app")["manifest"]["status"] == "ready"
    current = _archive(client, "pkg-app")

    async def nothing(*a, **kw):
        return {}
    with monkeypatch.context() as m:
        m.setattr(handoff_routes.skill_bundle, "archive_entries", nothing)
        without = _archive(client, "pkg-app")
    assert current == without

    # An explicit app decision, packaged again: still the same files.
    client.portal.call(s3.put, f"prototypes/{slug}/solution-form.json", json.dumps(
        {"form": "app", "memo": "화면이 본질", "decided_at": "2026-01-05T09:00:00Z"}))
    client.post("/projects/pkg-app/handoff/package", json={"fresh": True})
    assert _wait_settled(client, "pkg-app")["manifest"]["status"] == "ready"
    assert _archive(client, "pkg-app") == current


def test_a_skill_form_prototype_ships_its_bundle(env, tmp_path):
    client, s3, _ = env
    _seed(client, "pkg-skill", {p: f"# {p}\n" for p in B})
    slug = "customer-inquiry-triage"
    client.portal.call(s3.put, f"prototypes/{slug}/solution-form.json", json.dumps({
        "form": "ai-tool-with-system", "memo": "문의 이력이 티켓에 남는다",
        "record_name": "이슈 트래커 · 문의 메모", "target_tools": ["claude"],
        "decided_at": "2026-01-05T09:00:00Z"}))
    proto = tmp_path / "pkg-skill" / slug / "prototype"
    (proto / "skills" / "triage" / "references").mkdir(parents=True)
    (proto / "skills" / "triage" / "SKILL.md").write_text("---\nname: triage\n---\n", encoding="utf-8")
    (proto / "skills" / "triage" / "references" / "rules.md").write_text("# 분류 기준 v1\n", encoding="utf-8")
    (proto / "mcp").mkdir()
    (proto / "mcp" / "tools.ts").write_text('server.registerTool("add_memo", {})', encoding="utf-8")
    (proto / ".runtime-home").mkdir()
    (proto / ".runtime-home" / "tools.json").write_text(json.dumps({"server": "mock", "tools": [
        {"name": "add_memo", "description": "Write a memo (write).", "inputSchema": {
            "properties": {"location": {"type": "string"}, "author": {"type": "string"},
                           "criteriaVersion": {"type": "string"}, "memo": {"type": "string"}}}}]}),
        encoding="utf-8")
    client.post("/projects/pkg-skill/handoff/package")
    body = _wait_settled(client, "pkg-skill")
    assert body["manifest"]["status"] == "ready"
    assert "## 프로토타입 형태 (PM)" in body["files"]["decisions.md"]
    files = _archive(client, "pkg-skill")
    root = "pkg-skill-handoff/"
    assert files[root + "skill/triage/SKILL.md"].startswith(b"---\nname: triage")
    assert files[root + "skill/triage/references/rules.md"] == "# 분류 기준 v1\n".encode()
    assert "## `add_memo` (쓰기)" in files[root + "mcp-spec.md"].decode()
    assert "`location`" in files[root + "record-rules.md"].decode()
    assert "같은 하네스라" in files[root + "fidelity.md"].decode()
    assert "## AI 도구 형태로 검증한 프로토타입" in files[root + "README.md"].decode()
    assert "./pkg-skill-handoff/record-rules.md" in files[root + "start-prompt.md"].decode()
    assert "./pkg-skill-handoff/skill/" in files[root + "project-rules.md"].decode()
    # Still no prototype source beyond the skills, and no runtime state.
    assert not any(".runtime-home" in n or "/prototype/" in n for n in files)


def test_a_skill_form_with_no_tools_ships_no_mcp_spec_and_carries_the_judged_calls(env, tmp_path):
    client, s3, _ = env
    _seed(client, "pkg-notool", {p: f"# {p}\n" for p in B})
    slug = "customer-inquiry-triage"
    client.portal.call(s3.put, f"prototypes/{slug}/solution-form.json", json.dumps({
        "form": "ai-tool", "no_tools": True, "memo": "문의 내용은 사용자가 붙여 넣는다",
        "target_tools": ["claude"], "decided_at": "2026-01-05T09:00:00Z"}))
    client.portal.call(s3.put, f"demo-records/{slug}/20260105T090000Z-aaaaaa.json", json.dumps({
        "id": "20260105T090000Z-aaaaaa", "at": "2026-01-05T09:00:00Z", "gen": 1,
        "participants": [{"role": "상담원", "count": 2}], "notes": "",
        "tasks": [{"task": "문의 분류하기", "outcome": "done", "note": "",
                   "expected_skill": "triage", "invoked_skills": ["triage"], "skill_call": "right"}]}))
    proto = tmp_path / "pkg-notool" / slug / "prototype"
    (proto / "skills" / "triage").mkdir(parents=True)
    (proto / "skills" / "triage" / "SKILL.md").write_text("---\nname: triage\n---\n", encoding="utf-8")
    client.post("/projects/pkg-notool/handoff/package")
    body = _wait_settled(client, "pkg-notool")
    assert "개인 AI 도구 (skill만, 연결할 도구 없음)" in body["files"]["decisions.md"]
    assert "mcp-spec.md" not in body["files"] and "fidelity.md" in body["files"]
    files = _archive(client, "pkg-notool")
    root = "pkg-notool-handoff/"
    assert root + "mcp-spec.md" not in files and root + "skill/triage/SKILL.md" in files
    fidelity = files[root + "fidelity.md"].decode()
    assert "연결할 도구 없이 검증하기로 했습니다" in fidelity
    assert "판정한 과업 1개 중 1개에서 호출이 맞았습니다" in fidelity
    # The start prompt still points at the bundle, which has no tool spec to read.
    assert "./pkg-notool-handoff/skill/" in files[root + "start-prompt.md"].decode()


def test_the_adopted_variant_stands_for_its_spec_in_the_package(env, tmp_path):
    """Variants (proto/variants.py): the package takes the adopted variant's form and bundle, and
    the ledger lists every compared variant with whether it was adopted."""
    client, s3, _ = env
    _seed(client, "pkg-var", {p: f"# {p}\n" for p in B})
    slug = "customer-inquiry-triage"
    vid = f"{slug}~2"
    client.portal.call(s3.put, f"prototype-variants/{slug}.json", json.dumps({
        "base": slug, "variants": [{"id": vid, "created_at": "t"}], "adopted": vid,
        "adopted_reason": "대화로 충분했다", "adopted_at": "t"}))
    client.portal.call(s3.put, f"prototypes/{vid}/solution-form.json", json.dumps({
        "form": "ai-tool", "memo": "조회만 한다", "target_tools": ["claude"], "decided_at": "t"}))
    skills = tmp_path / "pkg-var" / vid / "prototype" / "skills" / "triage"
    skills.mkdir(parents=True)
    (skills / "SKILL.md").write_text("---\nname: triage\n---\n", encoding="utf-8")
    client.post("/projects/pkg-var/handoff/package")
    body = _wait_settled(client, "pkg-var")
    ledger = body["files"]["decisions.md"]
    assert f"| {vid} (채택) | 개인 AI 도구" in ledger
    assert f"| {slug} (비교, 채택 안 함) | 앱 |" in ledger
    files = _archive(client, "pkg-var")
    assert "pkg-var-handoff/skill/triage/SKILL.md" in files
    assert "pkg-var-handoff/record-rules.md" not in files       # ai-tool has no system of record


def test_a_spec_compared_as_variants_needs_an_adoption_before_the_package(env):
    client, s3, _ = env
    _seed(client, "pkg-pick", {p: f"# {p}\n" for p in B})
    slug = "customer-inquiry-triage"
    reg = {"base": slug, "variants": [{"id": f"{slug}~2", "created_at": "t"}]}
    client.portal.call(s3.put, f"prototype-variants/{slug}.json", json.dumps(reg))
    state = client.get("/projects/pkg-pick/handoff/readiness").json()
    assert state["blockers"] == ["variant_not_adopted"] and state["unadopted"] == [slug]
    resp = client.post("/projects/pkg-pick/handoff/package")
    assert resp.status_code == 409
    assert resp.json()["detail"]["blockers"] == ["variant_not_adopted"]
    client.portal.call(s3.put, f"prototype-variants/{slug}.json", json.dumps({**reg, "adopted": slug}))
    state = client.get("/projects/pkg-pick/handoff/readiness").json()
    assert state["blockers"] == [] and state["unadopted"] == []
    assert client.post("/projects/pkg-pick/handoff/package").status_code == 202
    _wait_settled(client, "pkg-pick")


def test_specs_without_variants_are_not_held(env):
    client, _, _ = env
    _seed(client, "pkg-plain", {p: f"# {p}\n" for p in B})
    state = client.get("/projects/pkg-plain/handoff/readiness").json()
    assert state["blockers"] == [] and state["unadopted"] == []


# ---- tracks: what the package says to start with, by the adopted forms ----

def test_the_track_follows_the_forms_of_every_prototype():
    assert package.track(1, [], False) == "app"
    # Mixed forms: an app is still to be built, so AI-DLC builds the product.
    assert package.track(2, [""], True) == "app" and package.track(2, [""], False) == "app"
    assert package.track(1, [""], True) == "ai-tool"
    assert package.track(2, ["a/", "b/"], True) == "ai-tool"
    assert package.track(1, [""], False) == "skills"
    assert package.track(2, ["a/", "b/"], False) == "skills"


def test_on_the_ai_tool_track_every_request_says_to_build_the_connections_not_an_app():
    for language, word in (("ko", "새 화면이나 앱은 만들지 않는다"), ("en", "do not build new screens or an app")):
        requests = re.findall(r"```text\n(.+?)\n```",
                              package.start_prompt(language, "x-handoff", [""], "ai-tool"), re.DOTALL)
        assert len(requests) == 6 and all(word in r and "./x-handoff/mcp-spec.md" in r for r in requests)
        # Mixed forms keep the product request: an app is still to be built.
        assert word not in package.start_prompt(language, "x-handoff", [""], "app")
        assert word not in package.start_prompt(language, "x-handoff")


def test_on_the_skills_track_the_rollout_guide_replaces_the_aidlc_files():
    present = [package.README, package.START_PROMPT, package.PROJECT_RULES, package.VISION]
    for language in ("ko", "en"):
        fixed = package.fixed_files(language, "x-handoff", design=False, skill_dirs=[""], track="skills",
                                    present=present)
        assert fixed[package.START_PROMPT] is None and fixed[package.PROJECT_RULES] is None
        guide, readme = fixed[package.ROLLOUT], fixed[package.README]
        assert "AI-DLC" in guide and "/aidlc" not in guide and "`skill/`" in guide and "`fidelity.md`" in guide
        assert "./x-handoff/" not in guide   # read from inside the unpacked folder
        assert package._labels(language)["blocks"]["this"] in guide
        assert "`rollout.md`" in readme and "start-prompt.md" not in readme and "project-rules.md" not in readme
        assert "technical-environment.md" not in readme and "`fidelity.md`" in readme
        assert not [f for f in package.lint(guide, language=language) if f.kind == "tech"]
    several = package.rollout("ko", "x-handoff", ["a/", "b/"])
    assert "`<폴더>/skill/`" in several and "`a`, `b`" in several
    # The other tracks ship the AI-DLC files and no guide.
    app = package.fixed_files("ko", "x-handoff", design=False, skill_dirs=[], track="app", present=present)
    assert package.ROLLOUT not in app and app[package.START_PROMPT] == package.start_prompt("ko", "x-handoff")


def _skill_form(**kw):
    from aipds.proto.solution_form import SolutionForm
    return SolutionForm(memo="m", decided_at="t", **kw)


def test_the_vision_prompt_knows_which_prototypes_are_ai_tools():
    """The model wrote a prototype validated as skills in the users' AI tool as an app — screens, page journeys,
    integrations it never had. The form goes into the facts and rule 11 says how to write it."""
    state = assess(B, {})
    plain = package.build_prompt(language="en", readiness=state, record=supplement.Supplement(), sources={})
    assert "\n11. " not in plain and "rolls the skills out" not in plain
    assert all("form" not in p for p in _facts(plain)["prototypes"])

    one = {"customer-inquiry-triage": _skill_form(form="ai-tool", no_tools=True, target_tools=["claude"])}
    prompt = package.build_prompt(language="en", readiness=state, record=supplement.Supplement(), sources={},
                                  forms=one)
    assert "\n11. " in prompt and "not a new app" in prompt
    facts = {p["spec"]: p for p in _facts(prompt)["prototypes"]}
    [triage] = [p for spec, p in facts.items() if "customer-inquiry-triage" in spec]
    assert "no tool connection" in triage["form"] and triage["the users' AI tools"] == ["Claude"]
    # One app left: the package still goes to AI-DLC.
    assert "rolls the skills out" not in prompt

    both = {**one, "flight-disruption-notice": _skill_form(form="ai-tool", no_tools=True)}
    assert "rolls the skills out" in package.build_prompt(
        language="en", readiness=state, record=supplement.Supplement(), sources={}, forms=both)
    connected = {**one, "flight-disruption-notice": _skill_form(
        form="ai-tool-with-system", record_name="이슈 트래커")}
    prompt = package.build_prompt(language="en", readiness=state, record=supplement.Supplement(), sources={},
                                  forms=connected)
    assert "rolls the skills out" not in prompt
    assert any(p.get("where records are kept") == "이슈 트래커" for p in _facts(prompt)["prototypes"])


def test_every_prototype_a_skill_with_no_tools_ships_a_rollout_guide_instead_of_aidlc(env, tmp_path):
    client, s3, _ = env
    _seed(client, "pkg-roll", {p: f"# {p}\n" for p in B})
    for slug in ("customer-inquiry-triage", "flight-disruption-notice"):
        client.portal.call(s3.put, f"prototypes/{slug}/solution-form.json", json.dumps({
            "form": "ai-tool", "no_tools": True, "memo": "사용자가 붙여 넣는다",
            "target_tools": ["claude"], "decided_at": "2026-01-05T09:00:00Z"}))
        skill = tmp_path / "pkg-roll" / slug / "prototype" / "skills" / slug
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text(f"---\nname: {slug}\n---\n", encoding="utf-8")
    client.post("/projects/pkg-roll/handoff/package")
    body = _wait_settled(client, "pkg-roll")
    assert body["manifest"]["status"] == "ready"
    files = body["files"]
    assert package.ROLLOUT in files and package.VISION in files
    assert package.START_PROMPT not in files and package.PROJECT_RULES not in files
    assert "`customer-inquiry-triage`, `flight-disruption-notice`" in files[package.ROLLOUT]
    zipped = _archive(client, "pkg-roll")
    root = "pkg-roll-handoff/"
    assert zipped[root + package.ROLLOUT].decode() == files[package.ROLLOUT]
    assert root + package.START_PROMPT not in zipped and root + package.PROJECT_RULES not in zipped
    assert root + "customer-inquiry-triage/skill/customer-inquiry-triage/SKILL.md" in zipped


# ---- this build, the increments after it, and the gates ----

def test_the_pm_judgment_reaches_the_prompts_and_the_ledger():
    """Validation was missing, waiting for a second round or negative far more often than passed (twenty workshop
    exports). The PM's call on handing off now is a fact the Handoff Status writes, with the lock when the PM holds."""
    record = supplement.Supplement(
        gate=supplement.Gate(decision="hold", updated_at="2026-12-14T00:00:00Z"),
        review=supplement.Review(confirmed=True, note="HR 연동을 맨 뒤로", updated_at="2026-12-14T00:00:00Z"))
    prompt = package.build_prompt(language="ko", readiness=assess(B, {}), record=record, sources={})
    facts = _facts(prompt)
    assert facts["PM's handoff judgment"]["judgment"].startswith("do not start yet")
    assert facts["PM's review of the increment plan"] == {
        "plan": "confirmed by the PM", "changes the PM asks for": "HR 연동을 맨 뒤로",
        "reviewed at": "2026-12-14T00:00:00Z"}
    # The lock is code's (start_conditions), not the model's to write.
    assert "Do not write the lock or the prerequisites" in _flat(prompt)
    increments = package.build_increments_prompt(
        language="ko", readiness=assess(B, {}), record=record, sources={}, vision=_OPEN,
        plan=[open_rows.Increment(name="HR 연동", holds="대상 자동 지정")])
    assert "1. HR 연동 — 대상 자동 지정" in increments and "the order table says PM 확정" in _flat(increments)
    assert "## 증분: <name>" in increments and "<<<FILE vision.md>>>" in increments
    text = ledger.build({}, record, "ko")
    assert "| 인계 판단 | 인계 보류(잠금) |" in text and "| 증분 계획 확인 | PM 확정 — HR 연동을 맨 뒤로 |" in text


def test_every_increment_the_questions_name_has_its_section():
    vision = _vision("""| ID | 질문 | 막는 것 | 답하는 방법 | 그동안 | 기본값과 다르면 | 근거 |
|---|---|---|---|---|---|---|
| O-01 | 서식 종류별 결재선은? | 증분: 서식 확장 | PM 결정 | — | 재설계 | discovery-document.md |
""")
    found = package.lint_increments(_INC, vision=vision, plan=["HR 연동"])
    assert [(f.file, f.term) for f in found if f.kind == "structure"] == [("increments.md", "증분: 서식 확장")]
    assert package.lint_increments(_INC, vision=_OPEN, plan=["HR 연동"]) == []
    cut = _INC.replace("## 출시 준비", "## 준비")
    assert [f.term for f in package.lint_increments(cut, vision=_OPEN) if f.kind == "structure"] == ["출시 준비"]


def test_a_last_version_in_the_earlier_layout_is_written_anew():
    """Editing the guide-shaped vision.md would keep its layout."""
    s3 = FakeS3Store()
    files = {p: f"# {p}\n" for p in B}
    old = "# 샘플몰 — Vision\n\n## Executive Summary\n요약\n\n### Open Questions\n"
    _run(_generate(s3, files, _writer(doc=old)))
    calls: list = []
    done = _run(_generate(s3, files, _writer(calls)))
    assert done.edited is False and "## The previous version" not in dict(calls)["vision"]


def test_a_citation_of_a_document_the_package_writes_is_not_outside_it():
    """Observed (a workshop run): increments.md cited vision.md on 54 lines and every one was flagged as outside the package."""
    sources = [D + "discovery-document.md", package.LEDGER, D + "validation-plan.md", D + "use-case-intake/use-cases.md"]
    doc = _INC.replace("## 출시 준비\n", "## 출시 준비\n- 잠금이 풀린 뒤 시작한다. [vision.md · 인계 상태]\n")
    assert _kinds(package.lint_increments(doc, vision=_OPEN, sources=sources), "citation") == []
    cites = _OPEN.replace("## 진행 조건\n", "## 진행 조건\n- 증분은 순서대로 더한다. [increments.md · 순서]\n")
    assert _kinds(package.lint(cites, sources=sources), "citation") == []
    # A file neither loaded nor written is still flagged.
    stray = _INC.replace("## 출시 준비\n", "## 출시 준비\n- 검토. [legal/memo.md · 결론]\n")
    assert [t for _, t in _kinds(package.lint_increments(stray, vision=_OPEN, sources=sources), "citation")] == [
        "legal/memo.md"]


def test_builder_values_go_to_questions_or_to_the_team_never_to_do_not_use():
    """Discovery often records that the builder's values are not requirements; the prompt says what that leaves, and the rules
    and the start request point AI-DLC at the section code renders."""
    for language in ("ko", "en"):
        lab = package._labels(language)
        prompt = _flat(package.build_prompt(language=language, readiness=assess(B, {}), record=supplement.Supplement(),
                                            sources={}))
        assert f'## {lab["spec"]["team_values"]}' in prompt
        assert '"team": a value the prototype\'s builder chose' in prompt
        assert "is never listed there, not even when the material or the ledger says" in prompt
        mandated = package.project_rules(language, "x-handoff").split("## Mandated\n")[1]
        assert lab["spec"]["team_values"] in mandated
        v2 = package.start_prompt(language, "x-handoff").split("## AI-DLC v1")[0]
        assert lab["spec"]["team_values"] in v2



def test_a_feature_inside_an_existing_service_carries_its_current_state_and_what_must_not_change():
    """AI-DLC's input guide asks work on an existing codebase for the current state and what must NOT change — Reverse
    Engineering reads the code, not the limits. The PM says which it is; a new product carries neither section."""
    existing = supplement.Supplement(context=supplement.Context(kind="existing"))
    for language in ("ko", "en"):
        lab = package._labels(language)
        cur, keep = lab["spec"]["current_state"], lab["spec"]["must_not_change"]
        plain = _flat(package.build_prompt(language=language, readiness=assess(B, {}), record=supplement.Supplement(),
                                           sources={}))
        inside = _flat(package.build_prompt(language=language, readiness=assess(B, {}), record=existing, sources={}))
        assert f"## {cur}" not in plain and f"## {keep}" not in plain
        assert f"## {cur}" in inside and f"## {keep}" in inside
        assert _facts(package.build_prompt(language=language, readiness=assess(B, {}), record=existing,
                                           sources={}))["product context"].startswith("a feature inside")

        # Only an existing service's vision.md must hold them.
        assert [t for _, t in _kinds(package.lint(_OPEN, language="ko"), "structure")] == []
        assert {t for _, t in _kinds(package.lint(_OPEN, language="ko", existing=True), "structure")} == {
            "현재 상태", "바꾸면 안 되는 것"}

        v2 = package.start_prompt(language, "x-handoff", existing=True).split("## AI-DLC v1")[0]
        requests = re.findall(r"```text\n(.+?)\n```", v2, re.DOTALL)
        assert all(cur in r and keep in r for r in requests[:2])
        assert cur not in package.start_prompt(language, "x-handoff")
        forbidden = package.project_rules(language, "x-handoff", existing=True).split("## Forbidden\n")[1].split(
            "## Mandated")[0]
        assert keep in forbidden and forbidden.count("- NEVER ") == 6
        assert keep not in package.project_rules(language, "x-handoff")


def test_what_must_not_change_is_always_a_candidate_for_an_existing_service():
    """Only the business knows what is off limits, so it is asked unless the material states it."""
    words = ledger.labels("ko")["topics"]
    lab = package._labels("ko")
    for record, expected in ((supplement.Supplement(), False),
                             (supplement.Supplement(context=supplement.Context(kind="existing")), True)):
        candidates, _ = open_rows.collect(assess(B, {}), record, {}, None, lab, words, "decisions.md · 인계")
        assert any(c.key == "topic:context.must_not_change" for c in candidates) is expected


# ---- start conditions: what keeps the package from starting, and how it is met ----

def _table(*rows):
    lab = package._labels("ko")
    out = []
    for rid, question, blocks, how, until in rows:
        out.append(open_rows.Row(id=rid, key=rid, question=question, source="s",
                                 **open_rows.derive(lab["blocks"][blocks], how, until, lab["impact"]["na"], lab)))
    return open_rows.Record(rows=out)


def test_start_conditions_come_from_the_judgment_and_the_facts_to_obtain():
    """A lock written in vision.md after the fact told the PM nothing to act on. Code lists what keeps the package from
    starting: no judgment, a hold, and the facts to obtain that block this build with nothing to build meanwhile."""
    table = _table(("O-01", "정답 표본은 언제 받나?", "this", "데이터 수령", "—"),
                   ("O-02", "사진을 밖으로 보내도 되나?", "this", "외부 확인", "—"),
                   ("O-03", "확신도 기준은?", "this", "PM 결정", "—"),            # a decision: the PM answers it, not a fact
                   ("O-04", "금지 품목 목록은?", "this", "외부 확인", "임시 목록"),  # something to build meanwhile
                   ("O-05", "광고 문구 검토는?", "release", "외부 확인", "—"))
    none = package.start_conditions(supplement.Supplement(), table, "ko")
    assert none.locked and [c.kind for c in none.conditions] == ["judgment", "prerequisite", "prerequisite"]
    assert [c.id for c in none.conditions[1:]] == ["O-01", "O-02"]

    k1, k2 = supplement.open_key("정답 표본은 언제 받나?"), supplement.open_key("사진을 밖으로 보내도 되나?")
    record = supplement.Supplement(
        gate=supplement.Gate(decision="check_first"),
        open_answers={k1: supplement.OpenAnswer(question="정답 표본은 언제 받나?", text="", pending_with="데이터팀"),
                      k2: supplement.OpenAnswer(question="사진을 밖으로 보내도 되나?", text="", release_only=True,
                                                meanwhile="내부 시험 사진만")})
    start = package.start_conditions(record, table, "ko")
    # Being checked is still open, with who checks it; moved to before release is no longer this build's.
    assert [(c.id, c.checking) for c in start.conditions] == [("O-01", "데이터팀")]
    record.open_answers[k1] = supplement.OpenAnswer(question="정답 표본은 언제 받나?", text="12/20 받음 (데이터팀)")
    assert not package.start_conditions(record, table, "ko").locked
    record.gate = supplement.Gate(decision="hold")
    assert [c.kind for c in package.start_conditions(record, table, "ko").conditions] == ["hold"]


def test_vision_opens_its_handoff_status_with_the_start_conditions_and_drops_a_lock_the_model_wrote():
    lab = package._labels("ko")
    doc = "# 제목\n\n## 인계 상태\n- 잠금: PM 판단 전에는 AI-DLC를 시작하지 않는다\n- 검증: 없음. [x.md]\n\n## 요약\n본문\n"
    locked = package.start_conditions(supplement.Supplement(), _table(("O-01", "정답 표본?", "this", "데이터 수령", "—")), "ko")
    out = package.insert_start(doc, locked, lab)
    status = out.split("## 인계 상태\n", 1)[1].split("## 요약", 1)[0]
    assert status.splitlines()[1] == f"- {lab['start']['locked']}"
    assert "  - O-01 (데이터 수령): 정답 표본?" in status and lab["start"]["judgment"] in status
    assert "PM 판단 전에는" not in status and "- 검증: 없음. [x.md]" in status
    # Building again does not stack the lines; once met, one line says so.
    again = package.insert_start(out, supplement.StartConditions(), lab)
    assert again.count(lab["start"]["locked"]) == 0 and again.count(lab["start"]["open"]) == 1
    assert "O-01" not in again.split("## 요약")[0]


def test_a_locked_package_has_no_request_to_paste_but_says_how_to_meet_its_conditions():
    for language in ("ko", "en"):
        lab = package._labels(language)
        start = package.start_conditions(supplement.Supplement(), _table(), language)
        text = package.start_prompt(language, "x-handoff", start=start)
        assert "```" not in text and "/aidlc" not in text
        assert lab["start"]["judgment"] in text
        assert ("확인 빌드부터" if language == "ko" else "Technical check first") in text
        assert "```text" in package.start_prompt(language, "x-handoff", start=supplement.StartConditions())


def test_the_package_is_built_only_after_the_pm_judges_the_handoff(env):
    client, s3, _ = env
    _seed(client, "pkg-judge", {p: f"# {p}\n" for p in B}, judged=False)
    r = client.post("/projects/pkg-judge/handoff/package")
    assert r.status_code == 409 and r.json()["detail"] == "judgment_needed"
    assert client.put("/projects/pkg-judge/handoff/supplement",
                      json={"open_answers": {}, "gate": {"decision": "check_first"}}).status_code == 200
    assert client.post("/projects/pkg-judge/handoff/package").status_code == 202
    body = _wait_settled(client, "pkg-judge")
    assert body["manifest"]["status"] == "ready"
    view = client.get("/projects/pkg-judge/handoff/supplement").json()
    assert view["gate"]["decision"] == "check_first" and view["start"] is not None


def test_what_the_pm_attached_in_the_build_chat_goes_into_the_zip_as_reference(env, tmp_path):
    """Brand tokens attached in the build chat were applied, yet the package had no `design/` — that folder holds only what
    the web planted from the admin profile. The attachments (images and Markdown only) go under `reference/`, a folder per
    prototype, and the README says they are reference, not code or scope."""
    client, s3, _ = env
    _seed(client, "pkg-ref", {p: f"# {p}\n" for p in B})
    tree = tmp_path / "pkg-ref" / "customer-inquiry-triage" / "attachments" / "ab12cd34"
    tree.mkdir(parents=True)
    (tree / "brand-tokens.md").write_text("# 토큰\n주 색: 그린\n", encoding="utf-8")
    (tree / "today.png").write_bytes(b"\x89PNG\r\n\x1a\n...")
    client.post("/projects/pkg-ref/handoff/package")
    body = _wait_settled(client, "pkg-ref")
    assert "`reference/`" in body["files"]["README.md"] and "reference/" not in body["files"]["start-prompt.md"]

    zf = zipfile.ZipFile(io.BytesIO(client.get("/projects/pkg-ref/handoff/package/archive").content))
    root = "pkg-ref-handoff/"
    assert zf.read(root + "reference/customer-inquiry-triage/ab12cd34/brand-tokens.md").decode() == "# 토큰\n주 색: 그린\n"
    assert root + "reference/customer-inquiry-triage/ab12cd34/today.png" in zf.namelist()
    assert not any(n.startswith(root + "prototype") for n in zf.namelist())


def test_the_readme_numbers_the_optional_folders_after_its_list():
    for language in ("ko", "en"):
        plain = package.readme(language)
        assert "`design/`" not in plain and "`reference/`" not in plain
        both = package.readme(language, design=True, reference=True)
        numbers = [int(n) for n in re.findall(r"^(\d+)\. ", both, re.MULTILINE)]
        assert numbers == list(range(1, len(numbers) + 1))
        only = package.readme(language, reference=True)
        assert re.search(r"^(\d+)\. `reference/`", only, re.MULTILINE).group(1) == str(numbers[-2])



def test_prototype_values_with_an_empty_team_section_are_flagged():
    """AI-DLC reads the section, finds nothing, and asks the PM about the marked values again."""
    marked = _OPEN.replace("1. 대상을 지정해 발송한다 [PM 결정].", "1. 대상을 지정해 발송한다, 제목은 40자 [프로토타입 값].")
    assert marked != _OPEN
    terms = [t for _, t in _kinds(package.lint(marked), "structure")]
    assert terms == ["개발팀이 정할 값 · [프로토타입 값]"]
    filled = marked.replace("## 개발팀이 정할 값\n없음.\n", "## 개발팀이 정할 값\n| 항목 | 근거 |\n|---|---|\n| 제목 40자 | s |\n")
    assert filled != marked and _kinds(package.lint(filled), "structure") == []
    # The rule and the process bullet name both, as one instruction.
    rules = package.project_rules("ko", "x")
    assert "[프로토타입 값]으로 표시된 값은 PM에게 묻지 않고" in rules
    prompt = _flat(package.build_prompt(language="ko", readiness=assess(B, {}), record=supplement.Supplement(), sources={}))
    assert 'not as a permission ("may be changed")' in prompt


def test_a_question_id_the_table_lacks_is_flagged_in_both_documents_and_rewritten():
    """The body cited O-09 and O-24, which the table did not have (second AI-DLC review, 3.3)."""
    ids = package._table_ids(_OPEN, package._labels("ko"))
    assert ids and "O-99" not in ids
    known = sorted(ids)[0]
    doc = _OPEN.replace("발송과 서명 수집이 끝까지 동작한다.", f"발송과 서명 수집이 끝까지 동작한다({known}·O-99).")
    assert doc != _OPEN
    assert [t for _, t in _kinds(package.lint(doc), "reference")] == ["O-99"]
    assert _kinds(package.lint(_OPEN), "reference") == []
    inc = "# 증분 목록\n\n- 증분 1은 O-98을 기다린다.\n"
    assert [t for _, t in _kinds(package.lint_increments(inc, vision=_OPEN), "reference")] == ["O-98"]

    # The rewrite gets the line with the table's rows, and takes a line only when the dangling ID is gone.
    flagged = package._rewritable(doc, package._labels("ko"), ids)
    (number, found), = [(n, f) for n, f in flagged.items() if any(x.kind == "reference" for x in f)]
    old = doc.splitlines()[number - 1]
    rows = [open_rows.Row(id=i, key=i, question="q", who="PM", when="빌드 전", until="—", source="s") for i in sorted(ids)]
    prompt = package.build_rewrite_prompt(language="ko", doc=doc, flagged=flagged, sources={}, rows=rows)
    assert f"- {known}: q" in prompt and "reference: an open-question ID" in prompt
    kept = json.dumps({"lines": [{"line": number, "text": old}]})
    assert package.apply_rewrites(doc, kept, flagged, ids)[1] == 0
    fixed = json.dumps({"lines": [{"line": number, "text": old.replace("·O-99", "")}]})
    out, accepted = package.apply_rewrites(doc, fixed, flagged, ids)
    assert accepted == 1 and "O-99" not in out



def test_a_question_sentence_does_not_name_the_build_it_blocks():
    """The sentence is the key its answer is kept under, so it stays as written after the PM moves the row; one that said
    "this build" then contradicted its own "blocks" cell (second AI-DLC review, 3.4)."""
    prompt = _flat(package.build_prompt(language="ko", readiness=assess(B, {}), record=supplement.Supplement(), sources={}))
    assert "Do not say in the sentence which build it blocks" in prompt



def test_the_product_form_says_both_when_this_build_runs_apart_from_the_existing_flow():
    """The PM chose "new" for a feature of an existing flow whose first build runs on its own (second AI-DLC review, 3.5)."""
    prompt = _flat(package.build_prompt(language="ko", readiness=assess(B, {}), record=supplement.Supplement(), sources={}))
    assert "this build runs on its own" in prompt and "as a point for the PM to confirm" in prompt



def test_done_criteria_are_checkable_in_this_build_as_scoped():
    """An access criterion in a build that ran on its own, with account sign-in left to the last increment, left the team to
    invent an authentication (second AI-DLC review, 3.6)."""
    prompt = _flat(package.build_prompt(language="ko", readiness=assess(B, {}), record=supplement.Supplement(), sources={}))
    assert "Each criterion is checkable in this build as scoped." in prompt
    assert "or move the criterion to that increment" in prompt



def test_a_technical_check_says_when_it_leaves_the_largest_uncertainty_to_an_increment():
    """The check measured time and cost while accuracy on the real taxonomy, what the value depends on, went to an increment
    (second AI-DLC review, section 4). The PM's to decide; the package says it."""
    prompt = _flat(package.build_prompt(language="ko", readiness=assess(B, {}), record=supplement.Supplement(), sources={}))
    assert "the material's largest uncertainty" in prompt and "naming that increment" in prompt
