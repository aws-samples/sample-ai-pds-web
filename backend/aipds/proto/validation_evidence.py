# backend/aipds/proto/validation_evidence.py — what validation feedback exists for one prototype.
#
# **Why this exists.** The survey and the demo notes are two routes to the same Step 6 (the rule's
# Step 5 Question 1 even offers "a combination of the above"), but each panel used to send its own
# request naming only its own file. Sent one after the other, the second request could rewrite
# `validation-results.md` from the second file alone and drop what the first had brought in. The
# Prototypes tab now has one "reflect" box that names every file the user picks — and the ones
# left out, so the agent keeps what it had already synthesized from them
# (discovery-config/CLAUDE.md, "Validation feedback"). This module tells that box what there is.
#
# Read-only and fail-soft per piece: a feedback file that cannot be read is reported as absent,
# not as an error that hides the other one.
from __future__ import annotations

import json
import logging
import re

from pydantic import BaseModel

from aipds.proto import demo_notes, layout
from aipds.survey.report_labels import labels as survey_labels
from aipds.survey.store import questionnaire_key

_log = logging.getLogger(__name__)

#: The aggregate's header line carrying the response count, in either project language
#: (survey/store._aggregate_markdown writes `- **{response_count}**: N`).
_COUNT_RE = re.compile(
    r"^- \*\*(?:" + "|".join(re.escape(survey_labels(lang)["response_count"])
                             for lang in ("ko", "en")) + r")\*\*: (\d+)\s*$",
    re.MULTILINE)


class SurveyEvidence(BaseModel):
    path: str
    #: Responses counted when the aggregate was last written; None if the header is unreadable.
    responses: int | None
    #: The live survey still takes answers, so the aggregate may grow after it is reflected.
    open: bool


class DemoEvidence(BaseModel):
    path: str
    sessions: int
    participants: int


class Evidence(BaseModel):
    survey: SurveyEvidence | None = None
    #: A survey exists but has no aggregate yet — "Synthesize results" comes first.
    survey_pending: bool = False
    demo: DemoEvidence | None = None
    #: The agent's Step 6 synthesis, if it has written one.
    results: str | None = None


async def _questionnaire_status(s3, slug: str) -> str | None:
    """The live survey's status ("open" / "closed"), or None when there is no survey."""
    try:
        data = json.loads(await s3.get(questionnaire_key(slug)))
    except FileNotFoundError:
        return None
    except Exception:  # noqa: BLE001 — unreadable reads as "exists, not open"
        _log.exception("could not read the questionnaire of %s", slug)
        return "closed"
    return data.get("status") if isinstance(data, dict) else "closed"


async def gather(s3, slug: str) -> Evidence:
    directory = layout.artifact_dir(slug)
    aggregate_key = layout.survey_aggregate_key(slug)
    results_key = layout.validation_results_key(slug)
    try:
        present = set(await s3.list(directory + "/"))
    except Exception:  # noqa: BLE001 — report nothing rather than fail the panel
        _log.exception("could not list %s for validation evidence", directory)
        present = set()

    evidence = Evidence(results=results_key if results_key in present else None)
    status = await _questionnaire_status(s3, slug)

    if aggregate_key in present:
        try:
            match = _COUNT_RE.search(await s3.get(aggregate_key))
            evidence.survey = SurveyEvidence(
                path=aggregate_key, responses=int(match.group(1)) if match else None,
                open=status == "open")
        except Exception:  # noqa: BLE001
            _log.exception("could not read %s for validation evidence", aggregate_key)
    elif status is not None:
        evidence.survey_pending = True

    records = await demo_notes.load(s3, slug)
    if records:
        evidence.demo = DemoEvidence(
            path=demo_notes.notes_key(slug), sessions=len(records),
            participants=sum(p.count for r in records for p in r.participants))
    return evidence
