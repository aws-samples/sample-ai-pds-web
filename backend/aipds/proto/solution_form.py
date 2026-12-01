# backend/aipds/proto/solution_form.py — the PM's decision on what form a prototype takes.
#
# **Why this exists.** Every workshop prototype used to be a new web app. Looked at along two
# axes — is the work a task or a workflow, and is there already a system that holds its flow and
# records — many review and lookup tasks could test the same hypothesis as a skill on top of the
# users' AI tool, and some "personal tool" tasks turned out to need a place to keep records. The
# upstream rules classify solutions (Agentic/Application, Standalone/integrated) but do not decide
# the deliverable's form, and they are not ours to change. So the form is a web-side decision the
# PM makes per prototype, before its first build, and it travels on to the build, the preview,
# validation and the handoff.
#
# **Who decides.** The PM. A suggestion can be asked for (same pattern as proto/demo_tasks.py: one
# model call on request, cached by a hash of the input documents, never during a build), but no
# candidate is preselected, and the decision needs the PM's one-line reason.
#
# **Changing it.** Once a prototype has build history the form is locked: changing it goes through
# the reset (routes/prototypes.reset_prototype), so validation evidence from builds of different
# forms never mixes. The reset keeps the old decision in its evidence snapshot
# (proto/reset_evidence.py) and then wipes `prototypes/{slug}/`, this file with it.
#
# **No decision means today's behaviour.** Every caller treats a missing file as `app`; the only
# added cost on that path is the one read here.
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from aipds import work_context as work_context_mod
from aipds.proto import layout
from aipds.proto.demo_notes import current_gen
from aipds.survey import inputs
from aipds.work_context import AiTool

_log = logging.getLogger(__name__)

Form = Literal["app", "ai-tool", "ai-tool-with-system", "pipeline"]
FORMS: tuple[str, ...] = ("app", "ai-tool", "ai-tool-with-system", "pipeline")
#: Forms built as skill + mock MCP instead of an app (proto-config/templates/skill-runtime).
SKILL_FORMS: frozenset[str] = frozenset({"ai-tool", "ai-tool-with-system"})

Scope = Literal["task", "workflow"]
RecordSystem = Literal["exists", "none", "not-needed"]

#: Discovery's living document — Envision's PR/FAQ is Part 1 of it (envision.md, Artifacts Created).
DISCOVERY_DOCUMENT = "aiplc-docs/discovery/discovery-document.md"
_MAX_DOC_CHARS = 40_000


def key(slug: str) -> str:
    return f"prototypes/{slug}/solution-form.json"


def suggestion_key(slug: str) -> str:
    return f"prototypes/{slug}/solution-form-suggestion.json"


def _now(now: datetime | None = None) -> str:
    return (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---- decision ----

class Decision(BaseModel):
    """What the PM submits."""
    form: Form
    scope: Scope | None = None
    record_system: RecordSystem | None = None
    #: The system of record's name as the users call it ("문서 위키 · 리뷰 코멘트"); shown in the
    #: preview's record pane.
    record_name: str = Field(default="", max_length=120)
    target_tools: list[AiTool] = Field(default_factory=list, max_length=6)
    #: The PM's one-line reason. Required: the decision is theirs, and the reason is what the
    #: ledger carries to development.
    memo: str = Field(min_length=1, max_length=300)
    #: `ai-tool` only: validate the skills with no tool connection at all, because every input
    #: comes from the user in chat or as an attachment. The PM ticks it — the build never drops the
    #: mock MCP on its own, since data access is the first thing real work runs into. Locked with
    #: the form once there is build history.
    no_tools: bool = False

    @model_validator(mode="after")
    def _no_tools_only_for_a_personal_ai_tool(self) -> "Decision":
        if self.no_tools and self.form != "ai-tool":
            raise ValueError("no_tools is only for the ai-tool form")
        return self


class SolutionForm(Decision):
    decided_at: str


async def load(s3, slug: str) -> SolutionForm | None:
    try:
        return SolutionForm.model_validate_json(await s3.get(key(slug)))
    except FileNotFoundError:
        return None
    except ValueError:
        _log.warning("unreadable %s; treated as no decision", key(slug))
        return None


async def load_many(s3, slugs) -> dict[str, SolutionForm]:
    """slug → decision, for the slugs that have one."""
    out: dict[str, SolutionForm] = {}
    for slug in slugs:
        decided = await load(s3, slug)
        if decided is not None:
            out[slug] = decided
    return out


async def form_of(s3, slug: str) -> str:
    """The decided form, `app` when there is none (today's behaviour). A failed read is also
    `app`: the list and hosting paths must keep working as they did before decisions existed."""
    try:
        decided = await load(s3, slug)
    except Exception:  # noqa: BLE001
        _log.exception("reading the form decision of %s failed; treated as app", slug)
        return "app"
    return decided.form if decided is not None else "app"


async def has_build_history(s3, slug: str) -> bool:
    """A source generation or a change history entry exists: the form is locked until a reset."""
    if await current_gen(s3, slug) is not None:
        return True
    return bool(await s3.list(layout.change_history_key(slug)))


class Locked(Exception):
    """The prototype has build history and the form would change: reset first."""


async def save(s3, slug: str, decision: Decision, *, now: datetime | None = None) -> SolutionForm:
    """Store the decision. Raises `Locked` when the form (or `no_tools`) changes on a prototype with
    build history (the other fields, such as the record name or the memo, can still be edited)."""
    current = await load(s3, slug)
    # Without a decision, existing builds are app builds (today's behaviour).
    built_as = current.form if current is not None else "app"
    built_without_tools = current.no_tools if current is not None else False
    if ((decision.form != built_as or decision.no_tools != built_without_tools)
            and await has_build_history(s3, slug)):
        raise Locked(slug)
    record = SolutionForm(**{**decision.model_dump(),
                             "record_name": decision.record_name.strip(),
                             "memo": " ".join(decision.memo.split()),
                             "target_tools": list(dict.fromkeys(decision.target_tools))},
                          decided_at=_now(now))
    await s3.put(key(slug), record.model_dump_json())
    return record


# ---- suggestion ----

class Evidence(BaseModel):
    quote: str = Field(max_length=300)
    #: Which input document, and where in it ("prototype spec · Target users").
    source: str = Field(default="", max_length=120)


class Axis(BaseModel):
    value: str
    evidence: list[Evidence] = Field(default_factory=list)


class Candidate(BaseModel):
    form: Form
    why: str = Field(max_length=400)
    #: What this form leaves out ("no screen of its own to show a dashboard").
    loses: str = Field(default="", max_length=400)


class Suggestion(BaseModel):
    key: str
    at: str
    scope: Axis
    record_system: Axis
    candidates: list[Candidate]
    #: Target AI tool is "none": a warning, the candidate is not dropped (design §7).
    no_target_tool: bool = False


class _Cache(BaseModel):
    entries: list[Suggestion] = Field(default_factory=list)


MAX_ENTRIES = 5


class Inputs(BaseModel):
    spec: str
    discovery: str | None = None
    pain_points: str | None = None
    work_context: str | None = None
    target_tools: list[str] = Field(default_factory=list)

    def key(self) -> str:
        h = hashlib.sha256()
        for part in (self.spec, self.discovery, self.pain_points, self.work_context):
            h.update((part or "").encode("utf-8"))
            h.update(b"\0")
        return h.hexdigest()[:32]


async def _optional(s3, k: str) -> str | None:
    try:
        text = await s3.get(k)
    except FileNotFoundError:
        return None
    except Exception:  # noqa: BLE001 — supporting documents are an enhancement
        _log.exception("could not read %s for the form suggestion", k)
        return None
    return text[:_MAX_DOC_CHARS] if text.strip() else None


async def gather(s3, slug: str, language: str = "ko") -> Inputs | None:
    try:
        spec = await s3.get(layout.spec_key(slug))
    except FileNotFoundError:
        return None
    ctx = await work_context_mod.load(s3)
    return Inputs(
        spec=spec[:_MAX_DOC_CHARS],
        discovery=await _optional(s3, DISCOVERY_DOCUMENT),
        pain_points=await inputs.pain_points(s3),
        work_context=(work_context_mod.to_markdown(ctx, language)
                      if ctx is not None and not ctx.is_empty() else None),
        target_tools=list(ctx.ai_tools) if ctx is not None else [],
    )


PROMPT_KO = """\
**출력의 모든 문장을 한국어로 써라.**

아래는 검증용 프로토타입 하나의 문서다. 이 프로토타입의 **결과물 형태** 후보를 PM에게 제시하라.
결정은 PM이 한다. 너는 근거를 정리하고 후보마다 무엇이 빠지는지 적는다.

두 축으로 판단한다.
1. 업무 범위(`scope`): `task`(결과를 읽고 끝나는 일) 또는 `workflow`(여러 단계·여러 사람을 거치며
   이력과 연속성이 필요한 일). 결과가 기록으로 남아야 하는 task도 기록 시스템 판단에서 고려한다.
2. 흐름·기록을 담는 시스템(`record_system`): `exists`(상태·이력·인계를 이미 맡은 시스템이 있음 —
   문서 위키, 이슈 트래커, 결재, CRM 등), `none`(개인 엑셀·메일·없음), `not-needed`(기록이 필요 없음).

형태:
- `ai-tool`: task + 기록 불필요. skill(+ 읽기용 MCP)
- `ai-tool-with-system`: workflow(또는 기록이 남아야 하는 task) + 시스템 있음. 팀 공유 skill, 기존
  시스템에 쓰는 MCP, 기록 규칙
- `app`: workflow + 시스템 없음. 흐름을 담을 그릇을 만드는 것이 본질
- `pipeline`: 처리량이 커서 사람이 대화로 다룰 수 없음

요구사항:
- 각 축의 `value`와 근거 `evidence`(문서에서 **그대로 옮긴** 짧은 인용 `quote`와 그 위치 `source`)를
  적는다. 근거가 문서에 없으면 evidence를 빈 배열로 두고 value는 가장 그럴듯한 값으로 둔다.
- 이력 대조, 재처리 이력, 판정 근거 보관처럼 **연속성**이 드러나면 workflow로 본다.
- `candidates`는 2~3개. 가장 맞는 형태부터. 각 후보에 `why`(왜 맞는가)와 `loses`(그 형태로 만들면
  검증하지 못하거나 빠지는 것)를 한두 문장으로 쓴다.

출력은 아래 형태의 JSON **하나만** 출력한다(설명·머리말·코드펜스 금지):
{{"scope": {{"value": "task|workflow", "evidence": [{{"quote": "...", "source": "..."}}]}},
 "record_system": {{"value": "exists|none|not-needed", "evidence": [...]}},
 "candidates": [{{"form": "app|ai-tool|ai-tool-with-system|pipeline", "why": "...", "loses": "..."}}]}}

프로토타입 명세:
---
{spec}
---
"""

PROMPT_EN = """\
**Write every sentence of the output in English.**

Below are the documents of one validation prototype. Present candidate **deliverable forms** for
it to the PM. The PM decides; you lay out the evidence and say what each candidate leaves out.

Judge along two axes.
1. Scope (`scope`): `task` (the result is read and the work ends) or `workflow` (several steps or
   people, needing history and continuity). A task whose result must stay on record also counts
   when judging the record system.
2. A system holding the flow and records (`record_system`): `exists` (a system already keeps the
   state, history and handover — document wiki, issue tracker, approvals, CRM…), `none`
   (personal sheets, mail, nothing), `not-needed` (nothing needs recording).

Forms:
- `ai-tool`: task + nothing to record. A skill (+ read-only MCP)
- `ai-tool-with-system`: workflow (or a task whose result must be recorded) + a system exists. A
  shared skill, an MCP that writes to the existing system, recording rules
- `app`: workflow + no system. Building the container for the flow is the point
- `pipeline`: volume too large for people to handle in conversation

Requirements:
- For each axis give `value` and `evidence` (short quotes copied **verbatim** from the documents in
  `quote`, with where they are in `source`). If the documents say nothing, leave evidence empty and
  give the most likely value.
- Treat visible **continuity** — checking past reviews, resubmission history, keeping the grounds
  of a decision — as a workflow.
- `candidates`: 2-3, best fit first. For each, `why` (why it fits) and `loses` (what cannot be
  validated or goes missing in that form), one or two sentences each.

Output **only one** JSON object of this shape (no explanation, preamble, or code fence):
{{"scope": {{"value": "task|workflow", "evidence": [{{"quote": "...", "source": "..."}}]}},
 "record_system": {{"value": "exists|none|not-needed", "evidence": [...]}},
 "candidates": [{{"form": "app|ai-tool|ai-tool-with-system|pipeline", "why": "...", "loses": "..."}}]}}

Prototype spec:
---
{spec}
---
"""

_PROMPTS = {"ko": PROMPT_KO, "en": PROMPT_EN}
_SECTIONS = {
    "ko": {"discovery": "Discovery 문서(PR/FAQ 포함)", "pain_points": "페인 포인트 분석(Envision)",
           "work_context": "업무 맥락(PM이 직접 적은 것)"},
    "en": {"discovery": "Discovery document (includes the PR/FAQ)",
           "pain_points": "Pain point analysis (Envision)",
           "work_context": "Work context (entered by the PM)"},
}


def build_prompt(docs: Inputs, language: str = "ko") -> str:
    lang = language if language in _PROMPTS else "ko"
    prompt = _PROMPTS[lang].format(spec=docs.spec)
    for field in ("discovery", "pain_points", "work_context"):
        text = getattr(docs, field)
        if text:
            prompt += f"\n{_SECTIONS[lang][field]}:\n---\n{text}\n---\n"
    return prompt


_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL)
_SCOPES = ("task", "workflow")
_RECORDS = ("exists", "none", "not-needed")


def _extract_json(reply: str) -> dict:
    fenced = _FENCE_RE.search(reply)
    candidate = fenced.group(1) if fenced else reply
    start, end = candidate.find("{"), candidate.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("no JSON object in reply")
    return json.loads(candidate[start:end + 1])


def _axis(data: object, allowed: tuple[str, ...]) -> Axis:
    if not isinstance(data, dict) or data.get("value") not in allowed:
        raise ValueError("axis value missing or unknown")
    evidence = []
    for item in data.get("evidence") or []:
        if not isinstance(item, dict):
            continue
        quote, source = item.get("quote"), item.get("source")
        if isinstance(quote, str) and quote.strip():
            source = source if isinstance(source, str) else ""
            evidence.append(Evidence(quote=" ".join(quote.split())[:300],
                                     source=" ".join(source.split())[:120]))
    return Axis(value=data["value"], evidence=evidence[:4])


def parse_reply(reply: str) -> tuple[Axis, Axis, list[Candidate]]:
    data = _extract_json(reply)
    scope = _axis(data.get("scope"), _SCOPES)
    record = _axis(data.get("record_system"), _RECORDS)
    out: list[Candidate] = []
    seen: set[str] = set()
    for item in data.get("candidates") or []:
        if not isinstance(item, dict) or item.get("form") not in FORMS or item["form"] in seen:
            continue
        why, loses = item.get("why"), item.get("loses")
        why = why if isinstance(why, str) else ""
        loses = loses if isinstance(loses, str) else ""
        if not why.strip():
            continue
        seen.add(item["form"])
        out.append(Candidate(form=item["form"], why=" ".join(why.split())[:400],
                             loses=" ".join(loses.split())[:400]))
    if not out:
        raise ValueError("no usable candidate in reply")
    return scope, record, out[:3]


async def _load_cache(s3, slug: str) -> _Cache:
    try:
        return _Cache.model_validate_json(await s3.get(suggestion_key(slug)))
    except FileNotFoundError:
        return _Cache()
    except ValueError:
        return _Cache()


async def view(s3, slug: str, language: str = "ko") -> tuple[Suggestion | None, bool]:
    """(suggestion to show, stale) — same rule as demo_tasks.view."""
    cache = await _load_cache(s3, slug)
    if not cache.entries:
        return None, False
    current = await gather(s3, slug, language)
    if current is not None:
        k = current.key()
        for entry in cache.entries:
            if entry.key == k:
                return entry, False
    return cache.entries[0], True


_locks: dict[tuple[str, str], asyncio.Lock] = {}


def _lock(project_id: str, slug: str) -> asyncio.Lock:
    lock = _locks.get((project_id, slug))
    if lock is None:
        lock = _locks[(project_id, slug)] = asyncio.Lock()
    return lock


async def suggest(s3, slug: str, agent, *, project_id: str, language: str,
                  refresh: bool = False, now: datetime | None = None,
                  attempts: int = 2) -> Suggestion | None:
    """The suggestion for the current documents, generating it if needed. None without a spec."""
    async with _lock(project_id, slug):
        docs = await gather(s3, slug, language)
        if docs is None:
            return None
        k = docs.key()
        cache = await _load_cache(s3, slug)
        if not refresh:
            for entry in cache.entries:
                if entry.key == k:
                    return entry
        prompt = build_prompt(docs, language)
        last_error: Exception | None = None
        for attempt in range(attempts):
            reply = await agent(prompt)
            try:
                scope, record, candidates = parse_reply(reply)
                break
            except Exception as exc:  # noqa: BLE001 — retry on any malformed reply
                last_error = exc
                _log.warning("form suggestion attempt %d failed: %s", attempt + 1, exc)
        else:
            raise ValueError(f"form suggestion failed: {last_error}")
        entry = Suggestion(key=k, at=_now(now), scope=scope, record_system=record,
                           candidates=candidates,
                           no_target_tool="none" in docs.target_tools)
        cache.entries = [entry, *[e for e in cache.entries if e.key != k]][:MAX_ENTRIES]
        await s3.put(suggestion_key(slug), cache.model_dump_json())
        return entry
