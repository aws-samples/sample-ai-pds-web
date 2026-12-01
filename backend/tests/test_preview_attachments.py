"""Word text for a skill preview attachment (proto/preview_attachments.py, routes/proto_public)."""
from __future__ import annotations

import io
import json

import pytest
from fastapi.testclient import TestClient

import aipds.app as app_module
from aipds.proto import preview_attachments as pa
from aipds.routes.proto_public import cookie_name
from fakes.in_memory_s3 import FakeS3Store


def _docx() -> bytes:
    from docx import Document
    doc = Document()
    doc.add_heading("반품 요청서", level=1)
    doc.add_paragraph("주문 SM-1002, 사유는 단순 변심입니다.")
    doc.add_paragraph("첫째 항목", style="List Bullet")
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text, table.cell(0, 1).text = "주문", "사유"
    table.cell(1, 0).text, table.cell(1, 1).text = "SM-1003", "상품 하자"
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def test_word_comes_back_as_plain_text_in_body_order():
    got = pa.docx_text("요청서.docx", _docx())
    assert got["kind"] == "text" and got["name"] == "요청서.docx"
    assert got["text"] == ("반품 요청서\n주문 SM-1002, 사유는 단순 변심입니다.\n첫째 항목\n"
                           "주문\t사유\nSM-1003\t상품 하자")
    # Text only, like the Claude apps: no Markdown rebuilt from styles.
    assert "#" not in got["text"] and "- " not in got["text"] and "|" not in got["text"]


@pytest.mark.parametrize("name,data,code", [
    ("표.xlsx", b"PK", "type"), ("문서.docx", b"not a zip", "damaged"),
    ("큰.docx", b"a" * (pa.MAX_BYTES + 1), "size"),
])
def test_refusals_have_codes(name, data, code):
    with pytest.raises(pa.Refused) as exc:
        pa.docx_text(name, data)
    assert exc.value.code == code


PID, SLUG = "attach-test", "returns"
TOKEN = "tok-123"  # nosec B105 - a made-up access token for the fake host, not a secret


class Host:
    def token_for(self, pid, slug):
        return TOKEN if (pid, slug) == (PID, SLUG) else None

    def resolve_token(self, token):
        return (PID, SLUG) if token == TOKEN else None


@pytest.fixture
def env(monkeypatch):
    s3 = FakeS3Store()
    monkeypatch.setattr(app_module, "s3_store_factory", lambda pid: s3)
    monkeypatch.setattr(app_module, "proto_host", lambda: Host())
    s3.blobs[f"prototypes/{SLUG}/solution-form.json"] = json.dumps(
        {"form": "ai-tool", "memo": "x", "decided_at": "t"})
    return s3


def _post(name, data, cookie=True):
    headers = {"Cookie": f"{cookie_name(PID, SLUG)}={TOKEN}"} if cookie else {}
    return TestClient(app_module.app).post(
        f"/proto/{PID}/{SLUG}/__aipds/docx-text", headers=headers,
        files={"file": (name, io.BytesIO(data), "application/octet-stream")})


def test_the_route_extracts_behind_the_access_cookie_and_stores_nothing(env):
    before = dict(env.blobs)
    resp = _post("요청서.docx", _docx())
    assert resp.status_code == 200 and "SM-1002" in resp.json()["text"]
    assert resp.headers["cache-control"] == "no-store"
    assert dict(env.blobs) == before
    assert _post("요청서.docx", _docx(), cookie=False).status_code == 404


def test_the_route_is_for_skill_forms_and_word_only(env):
    assert _post("표.xlsx", b"PK").json() == {"error": "type"}
    env.blobs[f"prototypes/{SLUG}/solution-form.json"] = json.dumps(
        {"form": "app", "memo": "x", "decided_at": "t"})
    assert _post("요청서.docx", _docx()).status_code == 404
