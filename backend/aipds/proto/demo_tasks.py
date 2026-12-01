# backend/aipds/proto/demo_tasks.py — suggested tasks for an in-person demo.
#
# **Why this exists.** The demo record (proto/demo_notes.py) asks for "tasks tried", and the
# most common feedback on it was that people did not know what to write there. The answer is
# already in the project: the spec's features (each tied to a pain point), its user flows and its
# validation hypothesis. The validation rule's own principle is "the PM confirms or adjusts — not
# writes from scratch" (prototype-validation.md, Intelligent Defaults); this applies it to the demo.
# The panel shows these as candidates to tick, never as pre-filled rows, and the outcome of each
# task is still chosen by the person who watched it.
#
# **What the suggestion is keyed by.** Not the build generation: a generation is cut on every
# source change inside a session, so keying by it would churn the list mid-workshop. The key is a
# hash of the documents the tasks are derived from — the spec, Discovery's spec-as-built, the change
# history (one entry per finished build session) and the pain point analysis. A session that only
# moved pixels around still adds a history entry, so it marks the suggestion stale; stale only
# shows a "suggest again" banner, it never swaps the list under someone who is mid-demo.
#
# **Where it lives.** `prototypes/{slug}/demo-tasks.json`, inside the tree a reset wipes: it is
# derived and can be regenerated, unlike the demo records, which are evidence and live outside.
# A handful of entries are kept per key so rolling the documents back finds its list again
# without another model call.
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
from datetime import datetime, timezone

from pydantic import BaseModel, Field

from aipds.proto import layout
from aipds.proto.demo_notes import current_gen
from aipds.survey import inputs

_log = logging.getLogger(__name__)

#: Entries kept per prototype (newest first).
MAX_ENTRIES = 5

#: Bounds on what the model returns. The task text has to fit demo_notes.TaskResult.task.
MAX_TASKS = 8
MIN_TASKS = 1

#: The change history grows by one entry per build session; the newest entries say most about
#: what is built now, so a long history keeps its tail.
_HISTORY_CHARS = 20_000

_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL)

#: Discovery's reconciled spec (discovery-config/CLAUDE.md, "spec-as-built").
SPEC_AS_BUILT = "spec-as-built.md"


def cache_key(slug: str) -> str:
    return f"prototypes/{slug}/demo-tasks.json"


class SuggestedTask(BaseModel):
    task: str = Field(min_length=1, max_length=200)
    #: Which pain point or hypothesis the task checks ("" when the model named none).
    validates: str = Field(default="", max_length=120)
    #: Skill forms: the skill this request should invoke, "" for a request no skill should take
    #: (demo_notes.TaskResult.expected_skill), None when not suggested. A candidate like the task:
    #: the person recording the demo can change it.
    expected_skill: str | None = Field(default=None, max_length=80)


class Suggestion(BaseModel):
    key: str
    at: str
    #: Source generation current when it was made (display only; None if unreadable).
    gen: int | None = None
    hypothesis: str = Field(default="", max_length=400)
    tasks: list[SuggestedTask]


class _Cache(BaseModel):
    entries: list[Suggestion] = Field(default_factory=list)


# ---- inputs ----

class Inputs(BaseModel):
    spec: str
    as_built: str | None = None
    history: str | None = None
    pain_points: str | None = None
    #: The deliverable form (proto/solution_form.py); "app" without a decision.
    form: str = "app"
    record_name: str = ""
    #: `ai-tool` validated with no tool connection (solution_form.Decision.no_tools).
    no_tools: bool = False

    def key(self) -> str:
        h = hashlib.sha256()
        for part in (self.spec, self.as_built, self.history, self.pain_points):
            h.update((part or "").encode("utf-8"))
            h.update(b"\0")
        # Only a non-app form joins the key, so suggestions cached before forms existed (and
        # every app prototype's) keep their key and are not marked stale.
        if self.form != "app":
            h.update(f"form:{self.form}:{self.record_name}".encode("utf-8"))
        if self.no_tools:
            h.update(b"no-tools")
        return h.hexdigest()[:32]


async def _optional(s3, key: str) -> str | None:
    """A supporting document, or None. Like survey/inputs, a failed read never blocks the call."""
    try:
        text = await s3.get(key)
    except FileNotFoundError:
        return None
    except Exception:  # noqa: BLE001 — supporting documents are an enhancement
        _log.exception("could not read %s for demo task suggestions", key)
        return None
    return text if text.strip() else None


async def gather(s3, slug: str) -> Inputs | None:
    """The documents the tasks derive from. None when the spec itself is missing."""
    try:
        spec = await s3.get(layout.spec_key(slug))
    except FileNotFoundError:
        return None
    history = await _optional(s3, layout.change_history_key(slug))
    if history and len(history) > _HISTORY_CHARS:
        history = history[-_HISTORY_CHARS:]
    from aipds.proto import solution_form
    decided = await solution_form.load(s3, slug)
    return Inputs(
        spec=spec,
        as_built=await _optional(s3, f"{layout.artifact_dir(slug)}/{SPEC_AS_BUILT}"),
        history=history,
        pain_points=await inputs.pain_points(s3),
        form=decided.form if decided is not None else "app",
        record_name=decided.record_name if decided is not None else "",
        no_tools=decided.no_tools if decided is not None else False,
    )


# ---- cache ----

async def _load_cache(s3, slug: str) -> _Cache:
    try:
        return _Cache.model_validate_json(await s3.get(cache_key(slug)))
    except FileNotFoundError:
        return _Cache()
    except ValueError:
        _log.warning("unreadable %s; starting a fresh cache", cache_key(slug))
        return _Cache()


async def view(s3, slug: str) -> tuple[Suggestion | None, bool]:
    """(suggestion to show, stale). The suggestion for the current documents if one was made,
    else the newest one marked stale, else (None, False)."""
    cache = await _load_cache(s3, slug)
    if not cache.entries:
        return None, False
    current = await gather(s3, slug)
    if current is not None:
        key = current.key()
        for entry in cache.entries:
            if entry.key == key:
                return entry, False
    return cache.entries[0], True


# ---- prompt ----

PROMPT_KO = """\
**과업·가설을 모두 한국어로 써라.** 아래 문서는 영어 헤딩을 쓰거나 다른 언어로 쓰여 있을 수
있다 — 필요하면 옮겨 쓰고, 출력은 한국어여야 한다.

아래는 검증용 프로토타입의 문서다. 이 프로토타입을 대상 사용자 3~5명에게 **직접 보여 주는
대면 시연**에서, 진행자가 참여자에게 시켜 볼 **과업** 목록을 만들어라. 진행자는 과업마다
참여자가 완료했는지, 막혔는지, 시도하지 않았는지를 기록하고, 그 기록은 검증 단계에서 페인
포인트와 가설이 맞았는지 판단하는 근거가 된다(prototype-validation.md Step 6).

요구사항:
- 과업 3~6개. 명세의 검증 가설과 주요 기능을 덮도록 고른다.
- **지금 빌드에 실제로 있는 기능만** 과업으로 만든다. 수정 이력이나 spec-as-built가 명세와
  다르면 그쪽이 이긴다 — 빠지거나 바뀐 기능, 명세의 Out of Scope에 있는 기능은 과업으로 만들지
  않는다. 만들어지지 않은 기능을 시키면 기록에 "시도 안 함"만 쌓여 신호가 되지 않는다.
- 과업은 **사용자가 이루려는 목표**로 쓴다(예: "오늘 처리해야 할 요청을 찾아 마무리하기").
  버튼 이름·메뉴 위치·클릭 순서를 적지 않는다 — 답을 알려 주는 셈이라 막히는 곳을 관찰할 수 없다.
- 과업 하나는 참여자에게 그대로 읽어 줄 수 있는 한 문장, 60자 안팎으로 쓴다.
- `validates`에는 그 과업이 확인하는 페인 포인트나 가설을 짧게 적는다(예: "PP#2 수작업 일정 조율").
  페인 포인트 번호가 문서에 있으면 번호를 쓴다. 해당하는 것이 없으면 빈 문자열로 둔다.
- `hypothesis`에는 명세의 검증 가설(Primary hypothesis)과 성공 기준을 진행자가 한눈에 볼 수
  있게 한두 문장으로 요약한다.
- 성능·보안·실제 데이터 정확성처럼 프로토타입으로 확인할 수 없는 것은 과업으로 만들지 않는다.

출력은 아래 형태의 JSON **하나만** 출력한다(설명·머리말·코드펜스 금지):
{{"hypothesis": "...", "tasks": [{{"task": "...", "validates": "..."}}]}}

명세:
---
{spec}
---
"""

PROMPT_EN = """\
**Write every task and the hypothesis in English.** The documents below may use other
languages — translate as needed; the output must be in English.

Below are the documents of a validation prototype. Write the list of **tasks** a facilitator
will ask participants to try during an **in-person demo** with 3-5 target users. For each task
the facilitator records whether the participant finished it, got stuck, or did not try it, and
those records are the evidence the validation step uses to judge whether the pain points and the
hypothesis held (prototype-validation.md Step 6).

Requirements:
- 3-6 tasks, chosen to cover the spec's validation hypothesis and main features.
- Make tasks **only from features that exist in the current build**. Where the change history or
  spec-as-built differs from the spec, they win — do not make tasks for features that were dropped
  or changed, or that the spec lists as Out of Scope. A task for something not built only piles
  up "not tried" records, which are no signal.
- Write each task as **the goal the user is trying to reach** (e.g. "Find today's pending request
  and close it out"). Do not name buttons, menu locations or click order — that gives the answer
  away, and then nobody can observe where people get stuck.
- Each task is one sentence the facilitator can read aloud as is, about 12 words.
- In `validates`, name briefly the pain point or hypothesis the task checks (e.g. "PP#2 manual
  scheduling"). Use the pain point number when the documents have one. Leave it an empty string
  when nothing applies.
- In `hypothesis`, summarize the spec's validation hypothesis (Primary hypothesis) and success
  criteria in one or two sentences the facilitator can take in at a glance.
- Do not make tasks for what a prototype cannot show, such as performance, security, or the
  accuracy of real data.

Output **only one** JSON object of this shape (no explanation, preamble, or code fence):
{{"hypothesis": "...", "tasks": [{{"task": "...", "validates": "..."}}]}}

Spec:
---
{spec}
---
"""

_PROMPTS = {"ko": PROMPT_KO, "en": PROMPT_EN}

_SECTIONS = {
    "ko": {"as_built": "spec-as-built(Discovery가 빌드에 맞춰 고친 명세 — 명세와 다르면 이쪽이 이긴다)",
           "history": "수정 이력(빌드 세션마다 바뀐 것, 오래된 순 — 명세와 다르면 이쪽이 이긴다)",
           "pain_points": "페인 포인트 분석(Envision) — validates의 번호는 여기서 가져온다"},
    "en": {"as_built": "spec-as-built (the spec Discovery reconciled with the build — wins over the spec)",
           "history": "Change history (what each build session changed, oldest first — wins over the spec)",
           "pain_points": "Pain point analysis (Envision) — take the numbers for `validates` from here"},
}


_FORM_SECTION = {
    "ko": {
        "ai-tool": ("결과물 형태(PM 결정): 개인 AI 도구 — 앱 화면이 아니라 사용자의 AI 도구에서 쓰는 skill과 "
                    "모의 MCP다. 과업은 참여자가 채팅으로 요청할 일로 쓰고(예: \"이 주문이 반품되는지 "
                    "판단하기\"), 화면 조작은 쓰지 않는다. 기대한 요청에 skill이 불리는지가 관찰 대상이다."),
        "ai-tool-with-system": ("결과물 형태(PM 결정): AI 도구 + 기존 시스템 — 사용자의 AI 도구에서 쓰는 skill과, "
                                "기존 시스템({record})에 기록을 남기는 모의 MCP다. 과업은 채팅으로 요청할 일로 "
                                "쓴다. **연속성을 확인하는 과업을 하나 이상 넣는다**(예: \"지난 판정 결과를 "
                                "불러와 이어서 판단하기\"): 앞 참여자나 앞 과업이 남긴 기록을 다음 과업이 "
                                "이어받는지, 결과가 기록처에 남는지가 관찰 대상이다."),
        "no_tools": ("결과물 형태(PM 결정): 개인 AI 도구, 연결할 도구 없음 — 앱 화면이 아니라 사용자의 AI "
                     "도구에서 쓰는 skill이고, 입력은 모두 참여자가 대화나 첨부로 준다. 과업은 참여자가 "
                     "채팅으로 요청할 일로, 참여자가 건넬 수 있는 자료로 쓴다. 조회·기록은 시키지 않는다. "
                     "기대한 요청에 skill이 불리는지가 관찰 대상이다."),
        "pipeline": ("결과물 형태(PM 결정): 파이프라인 대상 — 실제로는 사람이 대화로 다루지 않는 대량 처리다. "
                     "과업은 판정 로직(규칙, 임계값, 분류)이 맞는지 확인하는 일로 쓴다."),
        "record_default": "기록처",
        "skills": ("이 프로토타입의 skill 목록(이름: 언제 불리는지를 정하는 description):\n{catalog}\n"
                   "과업마다 `expected_skill`에 그 요청에 불려야 할 skill 이름을 위 목록에서 그대로 적는다. "
                   "**skill이 맡지 않는 요청 과업을 하나 넣고** 그 과업의 `expected_skill`은 빈 문자열로 둔다"
                   "(엉뚱한 요청에 skill이 불리는지 보는 과업). 출력의 각 과업 객체에 `expected_skill`을 넣는다."),
    },
    "en": {
        "ai-tool": ("Deliverable form (PM's decision): personal AI tool — not an app screen but a skill "
                    "and a mock MCP used in the users' AI tool. Write tasks as things a participant asks "
                    "for in chat (e.g. \"Decide whether this order can be returned\"), not screen "
                    "operations. What is observed is whether the skill is invoked for the request."),
        "ai-tool-with-system": ("Deliverable form (PM's decision): AI tool on an existing system — a skill "
                                "used in the users' AI tool and a mock MCP that writes to the existing "
                                "system ({record}). Write tasks as chat requests. **Include at least one "
                                "task that checks continuity** (e.g. \"Load the last review and continue "
                                "from it\"): what is observed is whether a later task picks up the record "
                                "an earlier participant or task left, and whether results land in the "
                                "system of record."),
        "no_tools": ("Deliverable form (PM's decision): personal AI tool with no tool connection — "
                     "skills used in the users' AI tool, with every input coming from the participant "
                     "in chat or as an attachment. Write tasks as chat requests built on material a "
                     "participant can hand over; do not ask for lookups or records. What is observed "
                     "is whether the skill is invoked for the request."),
        "pipeline": ("Deliverable form (PM's decision): pipeline candidate — in reality a bulk process "
                     "people do not handle in conversation. Write tasks that check the decision logic "
                     "(rules, thresholds, classifications)."),
        "record_default": "the system of record",
        "skills": ("This prototype's skills (name: the description that decides when it is invoked):\n"
                   "{catalog}\nFor each task, put in `expected_skill` the name, exactly as listed, of the "
                   "skill that request should invoke. **Include one task the skills do not cover** and "
                   "leave its `expected_skill` an empty string (it checks that no skill is invoked for an "
                   "off-scope request). Add `expected_skill` to every task object in the output."),
    },
}


def build_prompt(docs: Inputs, language: str = "ko", skills: list[dict] | None = None) -> str:
    """The suggestion prompt. Only the documents that exist get a section. `skills`
    (skill_runtime.skill_catalog) adds the expected-skill instructions for a skill form."""
    lang = language if language in _PROMPTS else "ko"
    prompt = _PROMPTS[lang].format(spec=docs.spec)
    labels = _SECTIONS[lang]
    for field in ("as_built", "history", "pain_points"):
        text = getattr(docs, field)
        if text:
            prompt += f"\n{labels[field]}:\n---\n{text}\n---\n"
    no_tools = docs.no_tools and docs.form == "ai-tool"
    form_text = _FORM_SECTION[lang]["no_tools"] if no_tools else _FORM_SECTION[lang].get(docs.form)
    if form_text:
        record = docs.record_name.strip() or _FORM_SECTION[lang]["record_default"]
        prompt += "\n" + form_text.replace("{record}", record) + "\n"
    if skills and docs.form in ("ai-tool", "ai-tool-with-system"):
        listed = "\n".join(f"- {sk['name']}: {sk['description']}" for sk in skills)
        prompt += "\n" + _FORM_SECTION[lang]["skills"].replace("{catalog}", listed) + "\n"
    return prompt


def _extract_json(reply: str) -> dict:
    fenced = _FENCE_RE.search(reply)
    candidate = fenced.group(1) if fenced else reply
    start, end = candidate.find("{"), candidate.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("no JSON object in reply")
    return json.loads(candidate[start:end + 1])


def parse_reply(reply: str, skills: list[dict] | None = None) -> tuple[str, list[SuggestedTask]]:
    """(hypothesis, tasks). Malformed items are dropped; no usable task at all raises. With
    `skills`, an `expected_skill` is kept only when it is one of their names or "" — a name the
    model made up is dropped to None (not checked), never kept as an expectation."""
    names = {sk["name"] for sk in skills or []}
    data = _extract_json(reply)
    tasks: list[SuggestedTask] = []
    seen: set[str] = set()
    for item in data.get("tasks") or []:
        if not isinstance(item, dict) or not isinstance(item.get("task"), str):
            continue
        text = " ".join(item["task"].split())[:200]
        if not text or text in seen:
            continue
        seen.add(text)
        validates = item.get("validates")
        validates = " ".join(validates.split())[:120] if isinstance(validates, str) else ""
        expected = item.get("expected_skill")
        expected = expected.strip() if isinstance(expected, str) and names else None
        if expected is not None and expected and expected not in names:
            expected = None
        tasks.append(SuggestedTask(task=text, validates=validates, expected_skill=expected))
    if len(tasks) < MIN_TASKS:
        raise ValueError("no usable task in reply")
    hypothesis = data.get("hypothesis")
    hypothesis = hypothesis.strip()[:400] if isinstance(hypothesis, str) else ""
    return hypothesis, tasks[:MAX_TASKS]


# ---- generation ----

#: One generation at a time per prototype: two people opening the panel together would
#: otherwise both pay for a model call. The backend is a single process (token_usage.py).
_locks: dict[tuple[str, str], asyncio.Lock] = {}


def _lock(project_id: str, slug: str) -> asyncio.Lock:
    lock = _locks.get((project_id, slug))
    if lock is None:
        lock = _locks[(project_id, slug)] = asyncio.Lock()
    return lock


async def suggest(s3, slug: str, agent, *, project_id: str, language: str,
                  refresh: bool = False, now: datetime | None = None,
                  attempts: int = 2, skills: list[dict] | None = None) -> Suggestion | None:
    """The suggestion for the current documents, generating it if needed.

    Without `refresh`, an existing entry for the same documents is returned as is — that is
    also what a caller waiting on the lock gets once the first call has finished. Returns None
    when the spec is missing.
    """
    async with _lock(project_id, slug):
        docs = await gather(s3, slug)
        if docs is None:
            return None
        key = docs.key()
        cache = await _load_cache(s3, slug)
        if not refresh:
            for entry in cache.entries:
                if entry.key == key:
                    return entry

        prompt = build_prompt(docs, language, skills)
        last_error: Exception | None = None
        for attempt in range(attempts):
            reply = await agent(prompt)
            try:
                hypothesis, tasks = parse_reply(reply, skills if docs.form in ("ai-tool", "ai-tool-with-system") else None)
                break
            except Exception as exc:  # noqa: BLE001 — retry on any malformed reply
                last_error = exc
                _log.warning("demo task suggestion attempt %d failed: %s", attempt + 1, exc)
        else:
            raise ValueError(f"demo task suggestion failed: {last_error}")

        at = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
        entry = Suggestion(key=key, at=at, gen=await current_gen(s3, slug),
                           hypothesis=hypothesis, tasks=tasks)
        kept = [e for e in cache.entries if e.key != key]
        cache.entries = [entry, *kept][:MAX_ENTRIES]
        await s3.put(cache_key(slug), cache.model_dump_json())
        return entry
