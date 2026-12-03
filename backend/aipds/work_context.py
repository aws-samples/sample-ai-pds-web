"""Work context — two optional, free-form facts about the work a project targets.

1. Where the work's history and state live today (a system name, or "personal sheets,
   mail, nowhere").
2. Which AI tools the target users can use at work.

**Why the web holds it.** These are inputs to the solution-form decision (proto/solution_form.py):
whether a prototype should be an app or an AI tool on top of an existing system depends on
whether a system of record exists, and on what tool the users would run a skill in. The
upstream rules have no question for either, and their question order is not ours to change
(steering-files/), so the PM types them here instead.

**Where it lives.** `work-context.json` at the project root, outside `aiplc-docs/` — the agent
never writes it and no stage document carries it. The PM can hand it to Discovery as an
ordinary uploaded Markdown file ("put into Discovery as material"), through the same upload
route a user's own files take, so neither the question order nor the runtime contract changes.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field

_log = logging.getLogger(__name__)

KEY = "work-context.json"

# "amazon-quick" is the stored value from before Amazon Quick became AWS Quick; only the labels changed.
AiTool = Literal["claude", "chatgpt", "kiro", "amazon-quick", "none", "unknown"]
AI_TOOLS: tuple[str, ...] = ("claude", "chatgpt", "kiro", "amazon-quick", "none", "unknown")

#: File name of the Markdown handed to Discovery.
UPLOAD_NAME = "work-context.md"


class WorkContext(BaseModel):
    record_location: str = Field(default="", max_length=500)
    ai_tools: list[AiTool] = Field(default_factory=list, max_length=len(AI_TOOLS))
    ai_tools_note: str = Field(default="", max_length=300)
    updated_at: str | None = None

    def is_empty(self) -> bool:
        return not (self.record_location.strip() or self.ai_tools or self.ai_tools_note.strip())


async def load(s3) -> WorkContext | None:
    """The saved context, or None. An unreadable object reads as none (it is optional input)."""
    try:
        return WorkContext.model_validate_json(await s3.get(KEY))
    except FileNotFoundError:
        return None
    except ValueError:
        _log.warning("unreadable %s; treated as empty", KEY)
        return None


async def save(s3, ctx: WorkContext, now: datetime | None = None) -> WorkContext:
    stamped = ctx.model_copy(update={
        "record_location": ctx.record_location.strip(),
        "ai_tools_note": ctx.ai_tools_note.strip(),
        "ai_tools": list(dict.fromkeys(ctx.ai_tools)),
        "updated_at": (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ"),
    })
    await s3.put(KEY, stamped.model_dump_json())
    return stamped


_TOOL_LABELS = {
    "ko": {"claude": "Claude", "chatgpt": "ChatGPT", "kiro": "Kiro",
           "amazon-quick": "AWS Quick", "none": "없음", "unknown": "모름"},
    "en": {"claude": "Claude", "chatgpt": "ChatGPT", "kiro": "Kiro",
           "amazon-quick": "AWS Quick", "none": "None", "unknown": "Unknown"},
}

_MD = {
    "ko": {
        "title": "# 업무 맥락 (PM 입력)",
        "intro": "PM이 웹 화면에서 직접 적은 업무 맥락이다. 인터뷰 답변과 같은 자료로 읽는다.",
        "record": "## 이 일의 이력과 상태가 지금 남는 곳",
        "tools": "## 대상 사용자가 업무에 쓸 수 있는 AI 도구",
        "note": "메모",
        "blank": "(적지 않음)",
    },
    "en": {
        "title": "# Work context (entered by the PM)",
        "intro": "Context the PM entered in the web UI. Read it as material, like interview answers.",
        "record": "## Where this work's history and state live today",
        "tools": "## AI tools the target users can use at work",
        "note": "Note",
        "blank": "(not given)",
    },
}


def to_markdown(ctx: WorkContext, language: str = "ko") -> str:
    """The Markdown handed to Discovery, in the project's language (not the UI's: the agent
    reads it, the same split as lib/startMessage.ts)."""
    lang = language if language in _MD else "ko"
    t, labels = _MD[lang], _TOOL_LABELS[lang]
    tools = ", ".join(labels[x] for x in ctx.ai_tools) or t["blank"]
    lines = [t["title"], "", t["intro"], "", t["record"], "",
             ctx.record_location.strip() or t["blank"], "", t["tools"], "", tools]
    if ctx.ai_tools_note.strip():
        lines += ["", f"{t['note']}: {ctx.ai_tools_note.strip()}"]
    return "\n".join(lines) + "\n"
