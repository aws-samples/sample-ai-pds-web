# backend/aipds/handoff/supplement.py — supplementary answers collected from the PM at handoff time.
#
# **Why this exists.** Depending on the starting point, material for some topics is missing (handoff/readiness). Path B and EP1
# skip Envision, so the problem's evidence, assumptions, and non-goals are empty, and only the PM can answer those.
# If we made them up, the harness could not tell them apart from facts, so the handoff tab asks only about those gaps
# (plans/2026-10-09-handoff-package.md §1).
#
# **The conditions for not undermining the rules determine the shape of this module.**
#
#   - Ask only where material is missing. Questions come deterministically from two places. One is the empty
#     sections in the assessment result (fixed questions); the other is the last open decisions that the PM is to answer
#     (`OpenQuestion`). Why the latter is needed: the assessment looks at file existence, so even when every section is
#     sourced, gaps in the content remain — in an observed case (ws-g), 7 PM decisions that blocked implementation, such as
#     retention period, identity-verification level, and permissions, were open, yet there were 0 supplementary questions. The model
#     does not compose new questions; it hands back verbatim the lines where the open decisions already say "ask the PM".
#     Of those, only lines whose timing is "빌드 전" (before build) are asked. In an observed case (ws-g), the PRD assigned 18 of 22
#     open questions to the PM, but only 7 blocked implementation — if even the list of supported languages or button
#     shapes is collected as free text before handoff, the PM cannot get past it. "빌드 중" (during build) lines state how to build
#     "답이 나올 때까지" (until an answer arrives), so they are folded away; they can still be answered if the PM wants.
#   - "PM(외부 확인)" lines are not decisions the PM chooses but facts to be obtained from legal, regulators, or partners.
#     Offering choices turns it into picking the desired conclusion (observed ws-g: for "증빙 효력을 갖는가?", "인정한다"
#     appeared as a choice). So we take only the answer received or, if not yet, who it is being confirmed with (`pending_with`).
#   - Existing content is not changed. The way to change it is the workspace. All that is collected here is answers to gaps.
#     Discovery answers are not asked again: every one of them is the PM's choice (handoff/ledger).
#   - No AI defaults are offered. In observed data, the PM picked the displayed default 89% of the time — a marked default
#     steers the choice, so these options carry none. Instead there is "모름" (unknown) (→ open question).
#     Choices are offered (`Option`). With blank free-text, each question was a small writing assignment. What produced the 89%
#     was the recommendation marker, not the choices, so choices are shown only when grounded in the source, without a
#     recommendation, and with the model's ordering erased (handoff/package.parse_options).
#   - If material for that section later appears as an AI-PLC artifact, that side wins. The answer is not deleted but
#     returned as "superseded" — we do not silently throw away what a person wrote.
#
# **The agent neither reads nor writes it.** The storage key (`handoff/supplement.json`) is inside the project
# prefix but outside the workspace. It matches none of the prefixes the runner restores (`aiplc-docs/`,
# `prototype/`, `uploads/`) nor the globs uploaded as the source of truth (workspace_sync.SYNC_GLOBS), so it never
# lands in the agent's local workspace. Export and delete handle the whole project prefix, so it goes along with them.
# Same discipline as `pending/`.
#
# **The frontend owns the question wording.** This module only defines ids and sections — on-screen text follows the UI
# language (i18n), and package composition finds answers by id.
from __future__ import annotations

import hashlib
import json
import logging
import re
from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field

from aipds.handoff.readiness import Readiness, Stage
from aipds.models import QuestionOption
from aipds.s3store import S3StoreLike

_log = logging.getLogger("aipds.handoff")

#: Project-relative key (S3Store prepends `projects/{pid}/`).
SUPPLEMENT_KEY = "handoff/supplement.json"

#: Supplementary questions per section. Asked when that section is not `sourced`. The order is the on-screen order.
#:
#: Sections 2 (audience), 4 (usage scenarios), and 5 (requirements) are not asked. Audience and usage scenarios also exist in Path B's
#: use cases and spec, and gaps in requirements belong to build-scope (what else needs to be built), not
#: to the PM's narrative.
QUESTIONS: tuple[tuple[str, str], ...] = (
    ("problem.evidence", "problem"),
    ("problem.why_now", "problem"),
    ("goals.success", "goals"),
    ("non_goals.list", "non_goals"),
    ("constraints.rules", "constraints"),
    ("constraints.nfr", "constraints"),
    ("assumptions.must_be_true", "assumptions"),
    ("assumptions.failure_reasons", "assumptions"),
)
_QUESTION_IDS = frozenset(qid for qid, _ in QUESTIONS)
#: Asked whatever the material holds. The non-functional needs: a constraints section the material covers rarely says who may
#: see or change what, how long records are kept, how many use it at once or what may be sent outside — observed (an AI-DLC
#: review of a real package): vision.md said all four were missing, the run skipped NFR Requirements, and the build handles
#: photos with personal data sent to an outside model. Unanswered, it becomes a question candidate (handoff/open_rows).
ALWAYS_ASKED = frozenset({"constraints.nfr"})

#: Upper bound for one answer. The screen is a multi-line input; anything beyond this is a pasted document — that is the job of uploads.
MAX_ANSWER_CHARS = 4000
#: Key for an open-question answer: `open:` + hash of the question sentence. Regeneration changes the number (O-03), so we
#: link by sentence — if a regenerated version changes the sentence, it appears as a new question and the answer stays in the record.
_OPEN_KEY = re.compile(r"^open:[0-9a-f]{12}$")
_MAX_OPEN_ANSWERS = 200
MAX_QUESTION_CHARS = 1000
MAX_PENDING_CHARS = 200


class Answer(BaseModel):
    text: str = Field(default="", max_length=MAX_ANSWER_CHARS)
    #: "모름" (unknown). Counts as answered, and its content goes to the open decisions.
    unknown: bool = False
    updated_at: str = ""


class OpenAnswer(Answer):
    #: The sentence of the question answered. Questions come from open decisions, which get regenerated — the record alone must
    #: tell what was answered so the next generation can use that answer.
    question: str = Field(max_length=MAX_QUESTION_CHARS)
    #: Who an external-confirmation question is currently being confirmed with. Counts as answered on its own, even without an answer (text).
    pending_with: str = Field(default="", max_length=MAX_PENDING_CHARS)
    #: The PM says this fact to obtain (an external check, data to receive, an organizational decision) is needed only before
    #: release, not before this build starts. The model classifies what a question blocks; this is the PM's call over it, and
    #: the next build's table follows it (open_rows.resolve). Only for facts to obtain: a PM decision is answered, not moved.
    release_only: bool = False
    #: What this build uses meanwhile, when the fact is needed only before release — required with it. Observed (an AI-DLC
    #: review of a package built so): the PM moved the real category taxonomy to before release, and nothing said what this
    #: build runs on; the run would have guessed or made a taxonomy up.
    meanwhile: str = Field(default="", max_length=MAX_ANSWER_CHARS)


#: The PM's handoff judgment — the gate vision.md's Handoff Status states before anything else. Observed (twenty workshop
#: exports): validation was missing, waiting for a second round or negative far more often than passed, and a package written
#: as if development could start hid that. The model reads the material's build decision; this is the PM's call on handing
#: off now. proceed: start (validation met its criteria, or the PM accepts its result) · anyway: hand off although
#: validation did not pass — with a reason · check_first: start with a technical check — this build becomes increment 0, which
#: measures on real data what validation could not reach, and the PM decides on the rest from its results (what the workshops
#: did by hand, rewriting the package's task as a narrower one) · hold: do not start yet (vision.md then says AI-DLC is locked).
#:
#: **The package is not built without it** (routes/handoff): a lock written into vision.md after the fact told the PM nothing they
#: could act on. Whether validation passed is the model's reading of the material, so code cannot tell when to ask — it always
#: asks, and a passed validation costs one click.
GateDecision = Literal["proceed", "anyway", "check_first", "hold"]
MAX_REASON_CHARS = 2000


class Gate(BaseModel):
    decision: GateDecision
    reason: str = Field(default="", max_length=MAX_REASON_CHARS)
    updated_at: str = ""


#: Whether the product is new or a feature inside a service or workflow already in use. The PM's call, not the model's: it
#: decides whether vision.md carries the current state and what must not change — AI-DLC's input guide asks both of work on
#: an existing codebase ("only you know which parts are off limits"), and Reverse Engineering reads the code, not the limits.
#: Observed (an AI-DLC review of a real package): a feature inside an existing selling flow went out with neither.
ProductContext = Literal["new", "existing"]


class Context(BaseModel):
    kind: ProductContext
    updated_at: str = ""


class Review(BaseModel):
    """The PM's review of the increment plan the last package proposed. The plan is the model's proposal until the PM
    confirms it; a note asks for changes the next generation applies."""
    confirmed: bool = False
    note: str = Field(default="", max_length=MAX_ANSWER_CHARS)
    updated_at: str = ""


class Supplement(BaseModel):
    answers: dict[str, Answer] = {}
    #: Answers to the PM's share of open decisions. Keyed by `open_key(question)`.
    open_answers: dict[str, OpenAnswer] = {}
    gate: Gate | None = None
    review: Review | None = None
    context: Context | None = None


def is_existing(record: "Supplement") -> bool:
    """The PM said the product is a feature inside a service or workflow already in use."""
    return record.context is not None and record.context.kind == "existing"


class AnswerIn(BaseModel):
    text: str = Field(default="", max_length=MAX_ANSWER_CHARS)
    unknown: bool = False


class OpenAnswerIn(AnswerIn):
    question: str = Field(max_length=MAX_QUESTION_CHARS)
    pending_with: str = Field(default="", max_length=MAX_PENDING_CHARS)
    release_only: bool = False
    meanwhile: str = Field(default="", max_length=MAX_ANSWER_CHARS)


class GateIn(BaseModel):
    decision: GateDecision
    reason: str = Field(default="", max_length=MAX_REASON_CHARS)


class ReviewIn(BaseModel):
    confirmed: bool = False
    note: str = Field(default="", max_length=MAX_ANSWER_CHARS)


class SupplementUpdate(BaseModel):
    """The whole form. Saving replaces — the state the screen holds is the record."""
    answers: dict[str, AnswerIn] = {}
    open_answers: dict[str, OpenAnswerIn] = Field(default={}, max_length=_MAX_OPEN_ANSWERS)
    gate: GateIn | None = None
    review: ReviewIn | None = None
    context: ProductContext | None = None


class OpenQuestion(BaseModel):
    """One line in the open decisions marked as for the PM to answer."""
    #: The number within the document (O-03). Changes on regeneration — for display only.
    id: str
    question: str
    #: Whether the timing is "빌드 전" (before build). Tables without a timing column (predating this distinction) or unknown values are
    #: treated as before build — asking once more is cheaper than missing one by not asking.
    blocking: bool = True
    #: The "답이 나올 때까지" (until an answer arrives) cell. How a during-build decision is handled in the meantime.
    until: str = ""
    #: The person to answer is "PM(외부 확인)" (PM, external confirmation) — a fact to obtain, not a decision to choose.
    external: bool = False


class Option(BaseModel):
    """A choice for one before-build decision. Only those grounded in the source remain (handoff/package.parse_options)."""
    text: str
    #: Evidence — a relative path under `discovery/` (including the question number for a question file).
    source: str


class QuestionView(BaseModel):
    id: str
    section: str
    answer: Answer | None


class Decision(BaseModel):
    """One answered Discovery question, as the handoff tab lists it so the PM can change it (routes/handoff.revise_answer, built by handoff/ledger.decisions)."""
    file: str
    number: int
    ask: str
    #: The raw answer (`"A"`, `"A: note"`, `"A,C"`, or free text) — what the question form starts from when asked again.
    answer: str
    stage: Stage = "other"
    #: The decision in words: the chosen options' text, or the free answer. From the letter alone the PM cannot tell what it is
    #: (measured: 40 items shown as "고른 답: A").
    choices: list[str] = []
    #: The PM's note in `"A: note"`.
    remark: str = ""
    options: list[QuestionOption] = []
    multi_select: bool = False
    #: The later round of the same gate that asked this question again (`…-questions-2.md`), if any — its answer stands.
    later_round: str = ""


class OpenQuestionView(BaseModel):
    key: str
    #: The number in the current version. Empty for a question that was answered earlier and dropped from the open decisions.
    id: str
    question: str
    answer: OpenAnswer | None
    until: str = ""
    external: bool = False
    #: Selectable choices. If empty, asked as free text. None for external-confirmation questions.
    options: list[Option] = []


class StartCondition(BaseModel):
    """One thing that keeps the package from starting (package.start_conditions). judgment: the PM has not judged the handoff ·
    hold: the PM holds it · prerequisite: a fact to obtain that blocks this build with nothing to build meanwhile."""
    kind: Literal["judgment", "hold", "prerequisite"]
    #: For a prerequisite: its row in the question table, and the key its answer is stored under.
    id: str = ""
    key: str = ""
    question: str = ""
    how: str = ""
    #: Who it is being checked with, as the handoff tab recorded it.
    checking: str = ""


class StartConditions(BaseModel):
    locked: bool = False
    conditions: list[StartCondition] = []


class SupplementView(BaseModel):
    #: Whether a last package exists. Without one, the open decisions cannot be read yet.
    has_package: bool = False
    questions: list[QuestionView]
    #: Has an answer, but material for that section now exists in AI-PLC artifacts. That side wins.
    superseded: list[QuestionView]
    #: The PM's share of the last open decisions whose timing is before build. Empty if there is no package.
    open_questions: list[OpenQuestionView] = []
    #: The PM's share, but fine to decide during the build. Folded away without asking — may still be answered.
    open_deferred: list[OpenQuestionView] = []
    #: Answered but not in the current open decisions — the answer was applied or the question sentence changed.
    #: Not deleted (same judgment as `superseded`).
    open_answered: list[OpenQuestionView] = []
    #: Every answered Discovery question — where the PM changes a decision. Not asked again, not counted as progress.
    decisions: list[Decision] = []
    gate: Gate | None = None
    review: Review | None = None
    context: Context | None = None
    #: What still keeps the last package from starting. None without a package.
    start: StartConditions | None = None


class InvalidSupplement(ValueError):
    """The form has an unknown question id or a malformed open-question key."""


#: Related IDs at the end of a question (`(R-08, C-05)`). Requirement numbers change on every regeneration, so they are
#: removed when checking whether it is the same question — otherwise the answer loses its question just because R-08 became R-09.
_ID_REF = re.compile(r"(?<![\w-])[A-Z]-\d+")
_EMPTY_PARENS = re.compile(r"[(（][\s,·、/]*[)）]")


def open_key(question: str) -> str:
    """Key of an open question. Based on the sentence, ignoring whitespace and related IDs."""
    normalized = " ".join(_EMPTY_PARENS.sub("", _ID_REF.sub("", question)).split())
    return "open:" + hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:12]


def view(readiness: Readiness, record: Supplement,
         open_questions: list[OpenQuestion] | None = None,
         options: dict[str, list[Option]] | None = None, *,
         has_package: bool = False,
         decisions: list[Decision] | None = None) -> SupplementView:
    open_sections = {s.key for s in readiness.sections if s.status in ("partial", "missing")}
    active: list[QuestionView] = []
    superseded: list[QuestionView] = []
    for qid, section in QUESTIONS:
        entry = QuestionView(id=qid, section=section, answer=record.answers.get(qid))
        if section in open_sections or qid in ALWAYS_ASKED:
            active.append(entry)
        elif entry.answer is not None:
            superseded.append(entry)
    asked: dict[str, OpenQuestionView] = {}
    deferred: dict[str, OpenQuestionView] = {}
    for q in open_questions or []:
        key = open_key(q.question)
        if key in asked or key in deferred:
            continue
        offered = q.blocking and not q.external
        entry = OpenQuestionView(key=key, id=q.id, question=q.question, until=q.until,
                                 external=q.external, answer=record.open_answers.get(key),
                                 options=(options or {}).get(key, []) if offered else [])
        (asked if q.blocking else deferred)[key] = entry
    answered = [OpenQuestionView(key=key, id="", question=a.question, answer=a)
                for key, a in record.open_answers.items() if key not in asked and key not in deferred]
    return SupplementView(has_package=has_package, questions=active, superseded=superseded,
                          open_questions=list(asked.values()),
                          open_deferred=list(deferred.values()), open_answered=answered,
                          decisions=decisions or [], gate=record.gate, review=record.review,
                          context=record.context)


def apply(previous: Supplement, update: SupplementUpdate, *, now: str | None = None) -> Supplement:
    """Form to record. Only changed answers get a new timestamp — if pressing save again made every answer
    look freshly written, "when was it filled in" would become meaningless."""
    unknown_ids = sorted(set(update.answers) - _QUESTION_IDS)
    if unknown_ids:
        raise InvalidSupplement(f"unknown question ids: {unknown_ids}")
    # The key comes from the question sentence. If it doesn't match, it could overwrite another question's answer.
    bad_open = sorted(k for k, a in update.open_answers.items()
                      if not _OPEN_KEY.match(k) or open_key(a.question) != k)
    if bad_open:
        raise InvalidSupplement(f"malformed open-question keys: {bad_open}")
    if update.gate is not None and update.gate.decision == "anyway" and not update.gate.reason.strip():
        raise InvalidSupplement("handing off anyway needs a reason")
    if any(a.release_only and not a.meanwhile.strip() for a in update.open_answers.values()):
        raise InvalidSupplement("needed only before release needs what this build uses meanwhile")
    stamp = now or _now()
    answers: dict[str, Answer] = {}
    for qid, given in update.answers.items():
        if (kept := _kept(previous.answers.get(qid), given, stamp)) is not None:
            answers[qid] = Answer(**kept)
    open_answers: dict[str, OpenAnswer] = {}
    for key, given in update.open_answers.items():
        pending = " ".join(given.pending_with.split())
        old = previous.open_answers.get(key)
        kept = _kept(old, given, stamp, pending)
        if kept is None and given.release_only:
            kept = {"text": "", "unknown": False, "pending_with": pending,
                    "updated_at": old.updated_at if old is not None and old.release_only else stamp}
        if kept is not None:
            meanwhile = given.meanwhile.strip() if given.release_only else ""
            if old is not None and (old.release_only != given.release_only or old.meanwhile != meanwhile):
                kept["updated_at"] = stamp
            open_answers[key] = OpenAnswer(question=" ".join(given.question.split()), release_only=given.release_only,
                                           meanwhile=meanwhile, **kept)
    return Supplement(answers=answers, open_answers=open_answers,
                      gate=_gate(previous.gate, update.gate, stamp), review=_review(previous.review, update.review, stamp),
                      context=_context(previous.context, update.context, stamp))


def _context(old: Context | None, given: ProductContext | None, stamp: str) -> Context | None:
    if given is None:
        return None
    return Context(kind=given, updated_at=old.updated_at if old is not None and old.kind == given else stamp)


def _gate(old: Gate | None, given: GateIn | None, stamp: str) -> Gate | None:
    if given is None:
        return None
    reason = given.reason.strip()
    same = old is not None and old.decision == given.decision and old.reason == reason
    return Gate(decision=given.decision, reason=reason, updated_at=old.updated_at if same and old else stamp)


def _review(old: Review | None, given: ReviewIn | None, stamp: str) -> Review | None:
    note = given.note.strip() if given else ""
    if given is None or (not given.confirmed and not note):
        return None
    same = old is not None and old.confirmed == given.confirmed and old.note == note
    return Review(confirmed=given.confirmed, note=note, updated_at=old.updated_at if same and old else stamp)


def _kept(old: Answer | None, given: AnswerIn, stamp: str,
          pending_with: str | None = None) -> dict | None:
    """One answer to record fields. A cleared cell is not an answer (None). Only open questions have `pending_with`."""
    text = given.text.strip()
    if not text and not given.unknown and not pending_with:
        return None
    same = (old is not None and old.text == text and old.unknown == given.unknown
            and getattr(old, "pending_with", "") == (pending_with or ""))
    kept = {"text": text, "unknown": given.unknown,
            "updated_at": old.updated_at if same and old else stamp}
    if pending_with is not None:
        kept["pending_with"] = pending_with
    return kept


async def load(s3: S3StoreLike) -> Supplement:
    """Empty record if absent. A corrupt record is read as empty with a warning — it does not block the screen
    (same judgment as pending_store returning None for a corrupt payload)."""
    try:
        raw = await s3.get(SUPPLEMENT_KEY)
    except FileNotFoundError:
        return Supplement()
    try:
        return Supplement.model_validate(json.loads(raw))
    except (json.JSONDecodeError, ValueError):
        _log.warning("handoff supplement record is unreadable — treating as empty")
        return Supplement()


async def save(s3: S3StoreLike, record: Supplement) -> None:
    await s3.put(SUPPLEMENT_KEY, record.model_dump_json())


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
