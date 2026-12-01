"""Work context (aipds/work_context.py) and its routes."""
from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

import aipds.app as app_module
from aipds import work_context
from aipds.work_context import WorkContext
from fakes.in_memory_s3 import FakeS3Store

PID = "work-context-test"
NOW = datetime(2026, 1, 5, 9, 0, tzinfo=timezone.utc)


async def test_save_trims_dedupes_and_stamps():
    s3 = FakeS3Store()
    saved = await work_context.save(s3, WorkContext(
        record_location="  주문 관리 시스템  ", ai_tools=["claude", "claude", "kiro"]), now=NOW)
    assert saved.record_location == "주문 관리 시스템"
    assert saved.ai_tools == ["claude", "kiro"]
    assert saved.updated_at == "2026-01-05T09:00:00Z"
    assert json.loads(s3.blobs[work_context.KEY])["ai_tools"] == ["claude", "kiro"]
    assert (await work_context.load(s3)) == saved


async def test_missing_or_broken_reads_as_none():
    s3 = FakeS3Store()
    assert await work_context.load(s3) is None
    s3.blobs[work_context.KEY] = "{not json"
    assert await work_context.load(s3) is None


def test_the_key_sits_outside_the_agent_documents():
    assert not work_context.KEY.startswith("aiplc-docs/")


def test_markdown_follows_the_project_language():
    ctx = WorkContext(record_location="개인 엑셀", ai_tools=["chatgpt", "none"],
                      ai_tools_note="사내 승인 대기")
    ko = work_context.to_markdown(ctx, "ko")
    assert "# 업무 맥락" in ko and "개인 엑셀" in ko and "ChatGPT, 없음" in ko
    assert "사내 승인 대기" in ko
    en = work_context.to_markdown(ctx, "en")
    assert "# Work context" in en and "ChatGPT, None" in en


def test_markdown_marks_what_was_left_blank():
    md = work_context.to_markdown(WorkContext(ai_tools=["unknown"]), "ko")
    assert "(적지 않음)" in md and "모름" in md


def test_unknown_tool_is_rejected():
    with pytest.raises(ValueError):
        WorkContext(ai_tools=["copilot"])


@pytest.fixture
def env(monkeypatch):
    s3 = FakeS3Store()
    monkeypatch.setattr(app_module, "s3_store_factory", lambda pid: s3)
    monkeypatch.setattr(app_module.registry, "is_registered", lambda pid: pid == PID)
    monkeypatch.setattr(app_module, "project_language", lambda pid: "ko")
    return s3


def test_routes_save_and_read_back(env):
    client = TestClient(app_module.app)
    url = f"/projects/{PID}/work-context"
    assert client.get(url).json() == {"context": None, "markdown": None,
                                      "upload_name": "work-context.md"}
    resp = client.put(url, json={"record_location": "문서 위키", "ai_tools": ["claude"]})
    assert resp.status_code == 200
    body = client.get(url).json()
    assert body["context"]["record_location"] == "문서 위키"
    assert "문서 위키" in body["markdown"]
    assert work_context.KEY in env.blobs


def test_routes_empty_context_offers_no_markdown(env):
    client = TestClient(app_module.app)
    url = f"/projects/{PID}/work-context"
    assert client.put(url, json={}).json()["markdown"] is None


def test_routes_reject_unknown_projects_and_bad_input(env):
    client = TestClient(app_module.app)
    assert client.get("/projects/nope/work-context").status_code == 404
    resp = client.put(f"/projects/{PID}/work-context", json={"ai_tools": ["copilot"]})
    assert resp.status_code == 422
