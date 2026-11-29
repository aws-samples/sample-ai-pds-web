"""What validation feedback exists for one prototype (proto/validation_evidence.py)."""
from __future__ import annotations

import json

from aipds.proto import demo_notes, validation_evidence
from aipds.proto.demo_notes import DemoRecordIn
from tests.fakes.in_memory_s3 import FakeS3Store

SLUG = "prototype"
DIR = "aiplc-docs/discovery/prototype"
QN = f"prototypes/{SLUG}/survey/questionnaire.json"


def _aggregate(label="응답 수", n=12):
    return f"# 설문 집계\n\n- **프로토타입**: prototype\n- **{label}**: {n}\n- **상태**: 진행 중\n"


async def _demo(s3, *counts):
    await demo_notes.add(s3, SLUG, DemoRecordIn.model_validate(
        {"participants": [{"role": "상담원", "count": c} for c in counts]}), language="ko")


async def test_nothing_is_nothing():
    got = await validation_evidence.gather(FakeS3Store(), SLUG)
    assert got.model_dump() == {"survey": None, "survey_pending": False, "demo": None,
                                "results": None}


async def test_both_routes_with_counts_and_the_survey_still_open():
    s3 = FakeS3Store()
    s3.blobs[f"{DIR}/survey-aggregate.md"] = _aggregate()
    s3.blobs[QN] = json.dumps({"status": "open"})
    await _demo(s3, 3, 1)
    await _demo(s3, 2)
    s3.blobs[f"{DIR}/validation-results.md"] = "# results"
    got = await validation_evidence.gather(s3, SLUG)
    assert got.survey.model_dump() == {"path": f"{DIR}/survey-aggregate.md",
                                       "responses": 12, "open": True}
    assert got.demo.model_dump() == {"path": f"{DIR}/demo-notes.md",
                                     "sessions": 2, "participants": 6}
    assert got.results == f"{DIR}/validation-results.md"


async def test_an_english_aggregate_is_read_and_a_closed_survey_is_not_open():
    s3 = FakeS3Store()
    s3.blobs[f"{DIR}/survey-aggregate.md"] = _aggregate("Responses", 4)
    s3.blobs[QN] = json.dumps({"status": "closed"})
    got = await validation_evidence.gather(s3, SLUG)
    assert (got.survey.responses, got.survey.open) == (4, False)


async def test_a_survey_without_an_aggregate_is_pending():
    s3 = FakeS3Store()
    s3.blobs[QN] = json.dumps({"status": "open"})
    got = await validation_evidence.gather(s3, SLUG)
    assert got.survey is None and got.survey_pending is True


async def test_an_unreadable_count_is_none_not_an_error():
    s3 = FakeS3Store()
    s3.blobs[f"{DIR}/survey-aggregate.md"] = "# hand-edited"
    got = await validation_evidence.gather(s3, SLUG)
    assert got.survey.responses is None
