# backend/tests/test_handoff_supplement.py — handoff/supplement and its routes
#
# Assessment inputs use the observed shapes from test_handoff_readiness (A1: ws-g, B: ws-n).
from __future__ import annotations

import asyncio
import json

import pytest
from fastapi.testclient import TestClient

import aipds.app as app_module
from aipds.app import app, registry
from aipds.handoff import supplement
from aipds.handoff.readiness import assess
from aipds.runner import AgentRunner
from aipds.workspace import Workspace
from aipds.workspace_sync import is_synced_key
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


STRATEGY = D + "product-strategy/strategy-questions.md"


def _ids(view):
    return [q.id for q in view.questions]


def test_path_b_asks_every_pm_only_question():
    v = supplement.view(assess(B, {}), supplement.Supplement())
    assert _ids(v) == [qid for qid, _ in supplement.QUESTIONS]
    assert all(q.answer is None for q in v.questions)


def test_a_fully_sourced_project_asks_nothing():
    v = supplement.view(assess(A1, {}), supplement.Supplement())
    assert v.questions == [] and v.superseded == []


def test_an_answer_whose_section_got_sourced_later_is_superseded_not_dropped():
    record = supplement.Supplement(answers={
        "problem.evidence": supplement.Answer(text="인터뷰 5명", updated_at="t")})
    v = supplement.view(assess(A1, {}), record)
    assert [q.id for q in v.superseded] == ["problem.evidence"]
    assert v.superseded[0].answer.text == "인터뷰 5명"


def test_apply_keeps_the_time_of_unchanged_answers():
    first = supplement.apply(supplement.Supplement(), supplement.SupplementUpdate(
        answers={"problem.evidence": supplement.AnswerIn(text="  인터뷰 5명 ")}), now="t1")
    assert first.answers["problem.evidence"].text == "인터뷰 5명"
    second = supplement.apply(first, supplement.SupplementUpdate(answers={
        "problem.evidence": supplement.AnswerIn(text="인터뷰 5명"),
        "problem.why_now": supplement.AnswerIn(unknown=True)}), now="t2")
    assert second.answers["problem.evidence"].updated_at == "t1"
    assert second.answers["problem.why_now"].unknown is True
    assert second.answers["problem.why_now"].updated_at == "t2"


def test_apply_drops_blank_answers_and_replaces_the_form():
    previous = supplement.Supplement(answers={
        "goals.success": supplement.Answer(text="x", updated_at="t0")})
    record = supplement.apply(previous, supplement.SupplementUpdate(answers={
        "problem.evidence": supplement.AnswerIn(text="   ")}), now="t1")
    assert record.answers == {}


@pytest.mark.parametrize("update", [
    supplement.SupplementUpdate(answers={"requirements.extra": supplement.AnswerIn(text="x")}),
    supplement.SupplementUpdate(open_answers={"open:000000000000": supplement.OpenAnswerIn(question="q", text="a")}),
])
def test_apply_rejects_unknown_ids_and_malformed_keys(update):
    with pytest.raises(supplement.InvalidSupplement):
        supplement.apply(supplement.Supplement(), update)


def test_the_record_lives_outside_what_the_agent_restores_or_publishes():
    """The agent neither reads nor writes supplementary answers; placing them under a prefix that
    is restored into the workspace or published to the source of truth would break that condition."""
    assert not is_synced_key(supplement.SUPPLEMENT_KEY)
    assert not supplement.SUPPLEMENT_KEY.startswith(AgentRunner._RESTORE_PREFIXES)


def test_load_treats_a_corrupt_record_as_empty():
    s3 = FakeS3Store()
    s3.blobs[supplement.SUPPLEMENT_KEY] = "{not json"
    assert asyncio.run(supplement.load(s3)) == supplement.Supplement()


client = TestClient(app)


def _project(monkeypatch, pid, files):
    monkeypatch.setenv("AIPDS_S3_BUCKET", "")
    s3 = FakeS3Store()
    monkeypatch.setattr(app_module, "s3_store_factory", lambda project_id: s3)
    async def make(project_id):
        return Workspace(FakeRunner())
    monkeypatch.setattr(app_module, "make_workspace", make)
    assert client.post("/projects", json={"project_id": pid}).status_code == 200
    ws = registry.get(pid)
    async def seed():
        for path, content in files.items():
            await ws.runner.write_file(path, content)
    asyncio.get_event_loop().run_until_complete(seed())
    return s3


def test_route_round_trip(monkeypatch):
    files = {p: "# x\n" for p in B} | {D + "use-case-intake/use-case-intake-questions.md": QUESTIONS}
    s3 = _project(monkeypatch, "supp-b", files)

    r = client.get("/projects/supp-b/handoff/supplement")
    assert r.status_code == 200
    body = r.json()
    assert len(body["questions"]) == len(supplement.QUESTIONS)
    # Discovery answers are the PM's — none is listed to confirm again.
    assert "confirmations" not in body

    r = client.put("/projects/supp-b/handoff/supplement", json={
        "answers": {"problem.evidence": {"text": "인터뷰 5명"},
                    "assumptions.failure_reasons": {"unknown": True}}})
    assert r.status_code == 200
    by_id = {q["id"]: q["answer"] for q in r.json()["questions"]}
    assert by_id["problem.evidence"]["text"] == "인터뷰 5명"
    assert by_id["assumptions.failure_reasons"]["unknown"] is True

    stored = json.loads(s3.blobs[supplement.SUPPLEMENT_KEY])
    assert set(stored["answers"]) == {"problem.evidence", "assumptions.failure_reasons"}
    # AI-PLC artifacts are not touched.
    assert not any(k.startswith("aiplc-docs/") for k in s3.blobs)


def test_route_rejects_unknown_question_ids(monkeypatch):
    _project(monkeypatch, "supp-bad", {p: "# x\n" for p in B})
    r = client.put("/projects/supp-bad/handoff/supplement",
                   json={"answers": {"requirements.extra": {"text": "x"}}})
    assert r.status_code == 422


def test_route_rejects_an_oversized_answer(monkeypatch):
    _project(monkeypatch, "supp-long", {p: "# x\n" for p in B})
    r = client.put("/projects/supp-long/handoff/supplement", json={
        "answers": {"problem.evidence": {"text": "x" * (supplement.MAX_ANSWER_CHARS + 1)}}})
    assert r.status_code == 422


# ---- The PM's share of open decisions ----

def _open(*questions):
    return [supplement.OpenQuestion(id=f"O-{i:02d}", question=q) for i, q in enumerate(questions, 1)]


def test_open_pm_questions_of_the_prd_are_asked_even_when_every_section_is_sourced():
    """Observed (ws-g): all 9 sections were sourced, so there were 0 supplementary questions, yet
    PRD item 9 had an open PM decision blocking implementation."""
    v = supplement.view(assess(A1, {}), supplement.Supplement(),
                        _open("보존 기간", "본인 확인 수준", "보존 기간"))
    assert v.questions == []
    assert [(q.id, q.question) for q in v.open_questions] == [("O-01", "보존 기간"),
                                                             ("O-02", "본인 확인 수준")]
    assert all(q.key == supplement.open_key(q.question) for q in v.open_questions)


def test_an_answered_question_that_left_the_prd_stays_on_record():
    answer = supplement.OpenAnswer(question="보존 기간", text="5년", updated_at="t")
    record = supplement.Supplement(open_answers={supplement.open_key("보존 기간"): answer})
    v = supplement.view(assess(A1, {}), record, _open("본인 확인 수준"))
    assert [q.question for q in v.open_questions] == ["본인 확인 수준"]
    assert [(q.question, q.answer.text) for q in v.open_answered] == [("보존 기간", "5년")]


def test_apply_keeps_open_answers_and_their_time():
    key = supplement.open_key("보존 기간")
    first = supplement.apply(supplement.Supplement(), supplement.SupplementUpdate(open_answers={
        key: supplement.OpenAnswerIn(question="보존  기간", text=" 5년 ")}), now="t1")
    assert first.open_answers[key].model_dump() == {
        "text": "5년", "unknown": False, "updated_at": "t1", "question": "보존 기간",
        "pending_with": "", "release_only": False, "meanwhile": ""}
    again = supplement.apply(first, supplement.SupplementUpdate(open_answers={
        key: supplement.OpenAnswerIn(question="보존 기간", text="5년")}), now="t2")
    assert again.open_answers[key].updated_at == "t1"


def test_apply_rejects_an_open_answer_whose_key_is_not_its_question():
    """If the key is not derived from the question text, it can overwrite another question's answer."""
    with pytest.raises(supplement.InvalidSupplement):
        supplement.apply(supplement.Supplement(), supplement.SupplementUpdate(open_answers={
            supplement.open_key("보존 기간"): supplement.OpenAnswerIn(question="권한", text="x")}))


def test_only_decisions_needed_before_build_are_asked():
    """Observed (ws-g): of the PM's 18 decisions, 7 blocked implementation. Decisions for during the
    build are collapsed, and options are attached only to decisions needed before the build."""
    questions = [
        supplement.OpenQuestion(id="O-01", question="보존 기간 (R-08)"),
        supplement.OpenQuestion(id="O-02", question="지원 외국어 목록 (R-02)", blocking=False,
                                until="목록을 바꿀 수 있게 만들고 영어·베트남어로 시작"),
    ]
    options = {supplement.open_key(q.question): [supplement.Option(text="3년", source="a.md"),
                                                 supplement.Option(text="5년", source="a.md")]
               for q in questions}
    answer = supplement.OpenAnswer(question="지원 외국어 목록 (R-02)", text="영어만")
    record = supplement.Supplement(open_answers={supplement.open_key(answer.question): answer})
    v = supplement.view(assess(A1, {}), record, questions, options)
    assert [(q.id, [o.text for o in q.options]) for q in v.open_questions] == [
        ("O-01", ["3년", "5년"])]
    assert [(q.id, q.until, q.options) for q in v.open_deferred] == [
        ("O-02", "목록을 바꿀 수 있게 만들고 영어·베트남어로 시작", [])]
    # An answer to a during-build decision stays next to that question; it does not move into "previously answered questions".
    assert v.open_deferred[0].answer.text == "영어만" and v.open_answered == []


def test_the_key_of_an_open_question_ignores_the_ids_it_points_at():
    """Requirement numbers change on every regeneration. An answer must not lose its question just because R-08 became R-09."""
    assert (supplement.open_key("보존 기간은? (R-08, C-05)") == supplement.open_key("보존 기간은? (R-09)")
            == supplement.open_key("보존  기간은?"))
    assert supplement.open_key("보존 기간은?") != supplement.open_key("링크 유효 기간은?")


def test_an_external_check_has_no_options_and_can_be_answered_with_who_is_checking():
    """Observed (ws-g): "증빙 효력을 갖는가?" ("does it have evidentiary force?") got "인정한다"
    ("acknowledged") as an option, which has the PM picking a fact that legal should answer."""
    q = supplement.OpenQuestion(id="O-01", question="전자 기록의 증빙 효력은? (C-01)", external=True)
    key = supplement.open_key(q.question)
    options = {key: [supplement.Option(text="인정", source="a.md"),
                     supplement.Option(text="불인정", source="a.md")]}
    v = supplement.view(assess(A1, {}), supplement.Supplement(), [q], options)
    assert v.open_questions[0].external and v.open_questions[0].options == []

    record = supplement.apply(supplement.Supplement(), supplement.SupplementUpdate(open_answers={
        key: supplement.OpenAnswerIn(question=q.question, pending_with=" 법무팀 ")}), now="t1")
    assert record.open_answers[key].pending_with == "법무팀" and record.open_answers[key].text == ""
    again = supplement.apply(record, supplement.SupplementUpdate(open_answers={
        key: supplement.OpenAnswerIn(question=q.question, pending_with="법무팀(10/20 회신)")}), now="t2")
    assert again.open_answers[key].updated_at == "t2"


def test_a_record_from_before_still_loads_and_drops_its_confirmations():
    """Records saved while the tab asked the PM to confirm AI-matched answers carry `confirmed`; they still load."""
    raw = json.dumps({"answers": {}, "confirmed": {STRATEGY + "#1": "t0"}, "open_answers": {}})
    record = supplement.Supplement.model_validate_json(raw)
    assert record == supplement.Supplement() and "confirmed" not in record.model_dump()


# ---- the handoff judgment and the review of the increment plan ----

def test_the_handoff_judgment_and_the_plan_review_are_kept_with_their_times():
    update = supplement.SupplementUpdate(
        gate=supplement.GateIn(decision="anyway", reason=" 검증 일정이 밀려 실데이터 엔진부터 만든다 "),
        review=supplement.ReviewIn(confirmed=True, note=""))
    record = supplement.apply(supplement.Supplement(), update, now="t1")
    assert record.gate == supplement.Gate(decision="anyway", reason="검증 일정이 밀려 실데이터 엔진부터 만든다",
                                          updated_at="t1")
    assert record.review == supplement.Review(confirmed=True, note="", updated_at="t1")
    # Saving the same again keeps the times; a change stamps anew.
    again = supplement.apply(record, update, now="t2")
    assert again.gate.updated_at == "t1" and again.review.updated_at == "t1"
    held = supplement.apply(record, supplement.SupplementUpdate(gate=supplement.GateIn(decision="hold")), now="t3")
    assert held.gate.decision == "hold" and held.gate.updated_at == "t3" and held.review is None


def test_handing_off_anyway_needs_a_reason():
    with pytest.raises(supplement.InvalidSupplement):
        supplement.apply(supplement.Supplement(), supplement.SupplementUpdate(
            gate=supplement.GateIn(decision="anyway", reason="  ")))


def test_an_empty_review_is_no_review():
    record = supplement.apply(supplement.Supplement(), supplement.SupplementUpdate(
        review=supplement.ReviewIn(confirmed=False, note=" ")))
    assert record.review is None


def test_the_product_context_is_kept_with_its_time_and_goes_into_the_ledger():
    from aipds.handoff import ledger
    first = supplement.apply(supplement.Supplement(), supplement.SupplementUpdate(context="existing"), now="2026-12-17T00:00:00Z")
    assert first.context == supplement.Context(kind="existing", updated_at="2026-12-17T00:00:00Z")
    assert supplement.is_existing(first)
    # Saving the same choice again keeps when it was made; clearing it removes it.
    again = supplement.apply(first, supplement.SupplementUpdate(context="existing"), now="2026-12-18T00:00:00Z")
    assert again.context.updated_at == "2026-12-17T00:00:00Z"
    assert supplement.apply(first, supplement.SupplementUpdate(), now="x").context is None
    rows = ledger._handoff_rows(first, ledger.labels("ko"))
    assert ("제품 맥락", "기존 서비스·업무 흐름 안에 들어가는 기능", "2026-12-17T00:00:00Z") in rows


def test_needed_only_before_release_is_kept_on_its_own_and_reaches_the_ledger():
    from aipds.handoff import ledger
    key = supplement.open_key("사진 외부 전송 검토")
    # Moving it needs what this build uses meanwhile: otherwise nothing says what the build runs on.
    with pytest.raises(supplement.InvalidSupplement):
        supplement.apply(supplement.Supplement(), supplement.SupplementUpdate(open_answers={
            key: supplement.OpenAnswerIn(question="사진 외부 전송 검토", release_only=True, meanwhile="  ")}), now="t1")
    rec = supplement.apply(supplement.Supplement(), supplement.SupplementUpdate(open_answers={
        key: supplement.OpenAnswerIn(question="사진 외부 전송 검토", release_only=True,
                                     meanwhile=" 내부 시험 사진만 쓴다 ")}), now="t1")
    assert rec.open_answers[key].release_only and rec.open_answers[key].updated_at == "t1"
    assert rec.open_answers[key].meanwhile == "내부 시험 사진만 쓴다"
    lab = ledger.labels("ko")
    rows = ledger._handoff_rows(rec, lab)
    assert ("사진 외부 전송 검토", f"{lab['release_only']} — {lab['meanwhile']}: 내부 시험 사진만 쓴다", "t1") in rows
    # Taking it back is a change of its own.
    back = supplement.apply(rec, supplement.SupplementUpdate(open_answers={
        key: supplement.OpenAnswerIn(question="사진 외부 전송 검토", pending_with="법무팀")}), now="t2")
    assert not back.open_answers[key].release_only and back.open_answers[key].updated_at == "t2"



def test_the_non_functional_needs_are_asked_whatever_the_material_holds(always_asked):
    """A covered constraints section rarely says who may see what, how long records are kept, how many use it at once or
    what may be sent outside — so it is asked even when every section is sourced."""
    v = supplement.view(assess(A1, {}), supplement.Supplement())
    assert [q.id for q in v.questions] == ["constraints.nfr"] and v.superseded == []
