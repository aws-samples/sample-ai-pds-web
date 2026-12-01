"""Attachments in a skill-form preview (proto/preview_attachments.py, routes/proto_public)."""
from __future__ import annotations

import base64
import io
import json
import re
import struct
import zlib

import pytest

from aipds.parsers import uploads
from aipds.proto import preview_attachments as pa
from aipds.proto.skill_runtime import TEMPLATE_DIR


def _png(w=4, h=4) -> bytes:
    raw = b"".join(b"\x00" + b"\xdc\x14\x14" * w for _ in range(h))

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def test_documents_become_text_with_the_discovery_converters():
    got = pa.prepare("메모.md", "# 메모\n주문 SM-1003".encode())
    assert got == {"name": "메모.md", "kind": "text", "text": "# 메모\n주문 SM-1003",
                   "truncated": False, "size": len("# 메모\n주문 SM-1003".encode())}
    long = pa.prepare("긴글.txt", ("가" * (uploads.MAX_CHARS + 10)).encode())
    assert long["truncated"] is True and len(long["text"]) == uploads.MAX_CHARS


def test_data_files_come_back_as_their_rows():
    got = pa.prepare("주문.csv", "id,item\nSM-1001,충전기\n".encode())
    assert got["kind"] == "text"
    assert "```csv" in got["text"] and "SM-1001,충전기" in got["text"]


def test_images_come_back_as_base64_within_the_bedrock_limit():
    png = _png()
    got = pa.prepare("화면.png", png)
    assert got["kind"] == "image" and got["media_type"] == "image/png"
    assert base64.b64decode(got["data"]) == png
    with pytest.raises(pa.Refused) as big:
        pa.prepare("큰.png", png + b"\0" * pa.MAX_IMAGE_BYTES)
    assert big.value.code == "image_size"


@pytest.mark.parametrize("name,data,code", [
    ("실행.exe", b"MZ", "type"), ("가짜.png", b"not an image", "damaged"),
    ("문서.docx", b"not a zip", "damaged"), ("큰.md", b"a" * (uploads.MAX_UPLOAD_BYTES + 1), "size"),
])
def test_refusals_have_codes(name, data, code):
    with pytest.raises(pa.Refused) as exc:
        pa.prepare(name, data)
    assert exc.value.code == code


def test_the_page_accepts_exactly_what_discovery_accepts():
    page = (TEMPLATE_DIR / "runtime" / "public" / "attach.mjs").read_text(encoding="utf-8")
    listed = set(re.findall(r'"(\.[a-z]+)"', page.split("export const ACCEPT")[1].split("]")[0]))
    assert listed == set(uploads.ALLOWED)


# ---- route ----

from fastapi.testclient import TestClient  # noqa: E402

import aipds.app as app_module  # noqa: E402
from aipds.routes.proto_public import cookie_name  # noqa: E402
from fakes.in_memory_s3 import FakeS3Store  # noqa: E402

PID, SLUG = "attach-test", "returns"


class Host:
    def __init__(self):
        self.tokens = {}

    def token_for(self, pid, slug):
        return self.tokens.get((pid, slug))

    def resolve_token(self, token):
        return next((k for k, v in self.tokens.items() if v == token), None)


@pytest.fixture
def env(monkeypatch):
    s3 = FakeS3Store()
    host = Host()
    host.tokens[(PID, SLUG)] = "tok-123"
    monkeypatch.setattr(app_module, "s3_store_factory", lambda pid: s3)
    monkeypatch.setattr(app_module, "proto_host", lambda: host)
    s3.blobs[f"prototypes/{SLUG}/solution-form.json"] = json.dumps(
        {"form": "ai-tool", "memo": "x", "decided_at": "t"})
    return s3


def _post(name, data, cookie=True):
    client = TestClient(app_module.app)
    headers = {"Cookie": f"{cookie_name(PID, SLUG)}=tok-123"} if cookie else {}
    return client.post(f"/proto/{PID}/{SLUG}/__aipds/attachment", headers=headers,
                       files={"file": (name, io.BytesIO(data), "application/octet-stream")})


def test_the_route_converts_behind_the_access_cookie_and_stores_nothing(env):
    before = dict(env.blobs)
    resp = _post("메모.md", "# 메모".encode())
    assert resp.status_code == 200 and resp.json()["text"] == "# 메모"
    assert resp.headers["cache-control"] == "no-store"
    assert dict(env.blobs) == before
    assert _post("메모.md", b"x", cookie=False).status_code == 404


def test_the_route_is_only_for_skill_forms_and_reports_refusals(env):
    assert _post("실행.exe", b"MZ").status_code == 415
    assert _post("실행.exe", b"MZ").json() == {"error": "type"}
    env.blobs[f"prototypes/{SLUG}/solution-form.json"] = json.dumps(
        {"form": "app", "memo": "x", "decided_at": "t"})
    assert _post("메모.md", b"x").status_code == 404
