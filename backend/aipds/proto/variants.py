# backend/aipds/proto/variants.py — one spec built in several forms, side by side.
#
# **Why this exists.** The PM decides a prototype's form (proto/solution_form.py), and the best
# evidence for that decision is having tried the same spec in another form. A reset throws the
# earlier build away, so nothing could be compared. A variant is the same spec with its own form,
# build tree, session, preview link, demo records, survey and reset; the original prototype is the
# first variant. The PM compares them on one table and adopts one (design §9).
#
# **What a variant shares and what it does not.** It reads its base's spec and the
# Discovery-written inputs (proto/layout.input_dir); every web-owned document it writes (change
# history, demo notes, survey copies) goes outside `aiplc-docs/` (proto/layout.artifact_dir), so
# Discovery never sees a variant's evidence by accident. Only the adopted variant's evidence and the
# comparison summary reach Discovery, as an uploaded file (`comparison_markdown`).
#
# **Limits (PM decisions, 2026-12-01).** At most three per spec including the base; forms must
# differ, since comparing forms is the point. Comparison is by demo records first; surveys are
# possible per variant.
from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import datetime, timezone

from pydantic import BaseModel, Field

from aipds.proto import demo_notes, layout, solution_form
from aipds.survey.store import responses_prefix

_log = logging.getLogger(__name__)

#: Variants per spec, the base included.
MAX_VARIANTS = 3


def registry_key(base: str) -> str:
    return f"{layout.VARIANTS_PREFIX}{base}.json"


def usage_key(slug: str) -> str:
    """One prototype's own build meter (token_usage.UsageRecorder key). Under `prototypes/{slug}/`,
    so a reset clears it with the build it measured."""
    return f"prototypes/{slug}/usage.json"


class Variant(BaseModel):
    id: str
    created_at: str


class Registry(BaseModel):
    base: str
    variants: list[Variant] = Field(default_factory=list)
    adopted: str | None = None
    adopted_reason: str = ""
    adopted_at: str | None = None

    def members(self) -> list[str]:
        return [self.base, *(v.id for v in self.variants)]


def _now(now: datetime | None = None) -> str:
    return (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")


async def load(s3, base: str) -> Registry:
    try:
        return Registry.model_validate_json(await s3.get(registry_key(base)))
    except FileNotFoundError:
        return Registry(base=base)
    except ValueError:
        _log.warning("unreadable %s; treated as no variants", registry_key(base))
        return Registry(base=base)


async def load_for_listing(s3, base: str) -> Registry:
    """`load` for read-only listing paths: any failure reads as no variants, so the card list keeps
    working as it did before variants existed. Never used before a write."""
    try:
        return await load(s3, base)
    except Exception:  # noqa: BLE001
        _log.exception("reading the variants of %s failed; listed without them", base)
        return Registry(base=base)


async def _save(s3, reg: Registry) -> None:
    await s3.put(registry_key(reg.base), reg.model_dump_json())


async def is_known(s3, slug: str) -> bool:
    """A non-variant id is always "known" here (the spec decides whether it exists); a variant id
    only when its base lists it."""
    if not layout.is_variant(slug):
        return True
    return slug in (await load(s3, layout.base_of(slug))).members()


class VariantError(ValueError):
    """Refused with a stable code (error_codes)."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


async def create(s3, base: str, decision: solution_form.Decision, *,
                 now: datetime | None = None) -> str:
    """Add a variant of `base` built as `decision.form`. Returns its id."""
    if layout.is_variant(base):
        raise VariantError("variant_of_variant")
    reg = await load(s3, base)
    if len(reg.members()) >= MAX_VARIANTS:
        raise VariantError("variant_limit")
    forms = [await solution_form.form_of(s3, m) for m in reg.members()]
    if decision.form in forms:
        raise VariantError("variant_same_form")
    taken = set(reg.members())
    number = next(n for n in range(2, MAX_VARIANTS + 2) if layout.variant_id(base, n) not in taken)
    vid = layout.variant_id(base, number)
    reg.variants.append(Variant(id=vid, created_at=_now(now)))
    await _save(s3, reg)
    await solution_form.save(s3, vid, decision, now=now)
    return vid


async def adopt(s3, base: str, slug: str, reason: str, *, now: datetime | None = None) -> Registry:
    reg = await load(s3, base)
    if slug not in reg.members():
        raise VariantError("variant_unknown")
    reg.adopted, reg.adopted_reason, reg.adopted_at = slug, " ".join(reason.split()), _now(now)
    await _save(s3, reg)
    return reg


async def forget(s3, variant: str) -> None:
    """Drop a variant from its base's list and delete its web-owned documents. The caller resets
    the variant first (routes/prototypes.reset_prototype — its evidence snapshot included)."""
    base = layout.base_of(variant)
    reg = await load(s3, base)
    reg.variants = [v for v in reg.variants if v.id != variant]
    if reg.adopted == variant:
        reg.adopted, reg.adopted_reason, reg.adopted_at = None, "", None
    await _save(s3, reg)
    await s3.delete_prefix(f"{layout.VARIANTS_PREFIX}{variant}/")
    await s3.delete_prefix(f"prototypes/{variant}/")


async def adopted_of(s3, base: str) -> str:
    """The variant that stands for `base` downstream (handoff): the adopted one, else the base."""
    reg = await load(s3, base)
    return reg.adopted if reg.adopted in reg.members() else base


# ---- comparison ----

_ENTRY = re.compile(r"^## ", re.MULTILINE)


async def _text(s3, key: str) -> str | None:
    try:
        return await s3.get(key)
    except FileNotFoundError:
        return None


async def _tokens(s3, slug: str) -> dict:
    raw = await _text(s3, usage_key(slug))
    total = {"requests": 0, "input": 0, "output": 0, "cache_read": 0, "cache_write": 0}
    if not raw:
        return total
    try:
        data = json.loads(raw)
    except ValueError:
        return total
    for models in (data.get("sources") or {}).values():
        for tiers in models.values():
            for counts in tiers.values():
                total["requests"] += int(counts.get("requests", 0))
                total["input"] += int(counts.get("input", 0))
                total["output"] += int(counts.get("output", 0))
                total["cache_read"] += int(counts.get("cache_read", 0))
                total["cache_write"] += int(counts.get("cache_write_5m", 0)) + int(
                    counts.get("cache_write_1h", 0))
    return total


async def row(s3, slug: str) -> dict:
    """What the comparison table shows for one variant. Counts and records only — no verdict."""
    from aipds.proto import skill_runtime
    decided = await solution_form.load(s3, slug)
    history = await _text(s3, layout.change_history_key(slug)) or ""
    records = await demo_notes.load(s3, slug)
    outcomes = {"done": 0, "stuck": 0, "skipped": 0}
    for r in records:
        for t in r.tasks:
            outcomes[t.outcome] += 1
    responses = [k for k in await s3.list(responses_prefix(slug)) if k.endswith(".json")]
    turns = await skill_runtime.archived_turns(s3, slug)
    skill_turns = sum(1 for t in turns if (t.get("summary") or {}).get("skills"))
    preview = skill_runtime.summarize(turns)
    return {
        "id": slug,
        "form": decided.form if decided else "app",
        "memo": decided.memo if decided else "",
        "build_sessions": len(_ENTRY.findall(history)),
        "tokens": await _tokens(s3, slug),
        "demo": {"sessions": len(records),
                 "participants": sum(p.count for r in records for p in r.participants),
                 **outcomes},
        "survey_responses": len(responses),
        "preview": {"conversations": preview["conversations"], "turns": preview["turns"],
                    "skill_turns": skill_turns, "record_writes": preview["record_writes"]},
    }


async def comparison(s3, base: str) -> dict:
    """The table. Without variants it is only the base's form (what the "add a variant" form
    needs) — the panel sits under every card, and a card with nothing to compare must not cost
    the reads of a full row."""
    reg = await load(s3, base)
    head = {"base": base, "max": MAX_VARIANTS, "adopted": reg.adopted,
            "adopted_reason": reg.adopted_reason, "adopted_at": reg.adopted_at,
            "base_form": await solution_form.form_of(s3, base)}
    if not reg.variants:
        return {**head, "rows": []}
    rows = await asyncio.gather(*(row(s3, m) for m in reg.members()))
    return {**head, "rows": list(rows)}


_FORM_NAMES = {
    "ko": {"app": "앱", "ai-tool": "개인 AI 도구", "ai-tool-with-system": "AI 도구 + 기존 시스템",
           "pipeline": "파이프라인"},
    "en": {"app": "App", "ai-tool": "Personal AI tool",
           "ai-tool-with-system": "AI tool + existing system", "pipeline": "Pipeline"},
}

_MD = {
    "ko": {
        "title": "# 형태별 변형 비교",
        "lead": ("같은 명세(`{spec}`)를 형태를 달리해 빌드하고 비교한 결과입니다. AI-PDS Web이 기록에서 "
                 "조립했고, 채택은 PM이 했습니다."),
        "adopted": "**채택한 변형**: `{id}` ({form}) — {reason} ({at})",
        "not_adopted": "**아직 채택한 변형이 없습니다.**",
        "cols": ("변형", "형태", "빌드 세션", "빌드 토큰(입력+출력)", "데모 과제 완료/막힘/시도 안 함",
                 "설문 응답", "미리보기 대화·턴(skill이 불린 턴)·기록처 쓰기"),
        "mark": " (채택)",
        "rule": ("채택하지 않은 변형의 근거는 비교 대상일 뿐입니다. 검증 결론(Step 6)의 근거로 쓰지 "
                 "마세요. 원본 명세 옆의 수정 이력·데모 기록·설문 취합이 채택하지 않은 변형의 것이면 "
                 "같은 규칙을 따릅니다."),
        "evidence": "## 채택한 변형의 근거",
        "history": "### 수정 이력", "demo": "### 데모 기록", "survey": "### 설문 취합",
    },
    "en": {
        "title": "# Variant comparison by form",
        "lead": ("The same spec (`{spec}`) built in different forms and compared. Assembled by "
                 "AI-PDS Web from the records; the PM made the adoption."),
        "adopted": "**Adopted variant**: `{id}` ({form}) — {reason} ({at})",
        "not_adopted": "**No variant adopted yet.**",
        "cols": ("Variant", "Form", "Build sessions", "Build tokens (in+out)",
                 "Demo tasks done/stuck/not tried", "Survey responses",
                 "Preview conversations · turns (skill invoked) · record writes"),
        "mark": " (adopted)",
        "rule": ("Evidence of variants not adopted is comparison only — do not base the validation "
                 "conclusion (Step 6) on it. If the change history, demo notes or survey aggregate "
                 "next to the base spec belong to a variant not adopted, the same applies."),
        "evidence": "## Evidence of the adopted variant",
        "history": "### Change history", "demo": "### Demo notes", "survey": "### Survey aggregate",
    },
}


async def comparison_markdown(s3, base: str, language: str = "ko") -> str:
    """The file handed to Discovery: the table, the adoption, and — when the adopted variant is
    not the base — that variant's own evidence, which otherwise lives outside `aiplc-docs/`."""
    lang = language if language in _MD else "ko"
    t, names = _MD[lang], _FORM_NAMES[lang]
    data = await comparison(s3, base)
    parts = [t["title"], "", t["lead"].replace("{spec}", layout.spec_key(base)), ""]
    adopted = data["adopted"]
    if adopted:
        form = next((r["form"] for r in data["rows"] if r["id"] == adopted), "app")
        parts.append(t["adopted"].format(id=adopted, form=names.get(form, form),
                                         reason=data["adopted_reason"] or "-",
                                         at=data["adopted_at"] or "-"))
    else:
        parts.append(t["not_adopted"])
    parts += ["", "| " + " | ".join(t["cols"]) + " |", "|" + "---|" * len(t["cols"])]
    for r in data["rows"]:
        tok, demo, prev = r["tokens"], r["demo"], r["preview"]
        parts.append("| " + " | ".join([
            f"`{r['id']}`" + (t["mark"] if r["id"] == adopted else ""),
            names.get(r["form"], r["form"]), str(r["build_sessions"]),
            f"{tok['input'] + tok['output']:,}",
            f"{demo['done']}/{demo['stuck']}/{demo['skipped']}",
            str(r["survey_responses"]),
            f"{prev['conversations']} · {prev['turns']}({prev['skill_turns']}) · {prev['record_writes']}",
        ]) + " |")
    parts += ["", t["rule"], ""]
    if adopted and adopted != base:
        parts += [t["evidence"], ""]
        for label, key in ((t["history"], layout.change_history_key(adopted)),
                           (t["demo"], demo_notes.notes_key(adopted)),
                           (t["survey"], layout.survey_aggregate_key(adopted))):
            text = await _text(s3, key)
            if text and text.strip():
                body = re.sub(r"^(#+) ", r"###\1 ", text.strip(), flags=re.MULTILINE)
                parts += [label, "", body, ""]
    return "\n".join(parts) + "\n"
