# backend/aipds/proto/preview_attachments.py — the one attachment a skill preview cannot pass as is.
#
# The skill preview (proto-config/templates/skill-runtime) hands attached files to the model the way
# the Claude apps do, so validation sees what the target tool would see. Images, PDFs and text files
# go through unchanged (runtime/attachments.mjs). A Word document has no native block; the Claude
# apps take it by **extracting its text only** (support.claude.com, "Upload files to Claude": "For
# non-PDF documents: Claude extracts text only"). The browser cannot read DOCX, so the page sends it
# here and gets that text back.
#
# Deliberately not the Discovery converter (parsers/uploads._docx_to_markdown): that one rebuilds
# headings, lists and tables as Markdown to make analysis easier, which is more than the apps give
# the model. This is plain text in body order — paragraphs as lines, a table's cells tab-separated.
#
# Nothing is stored; the text goes back to the page and into one turn's message. Spreadsheets
# (XLSX) are not handled: the apps take them only with code execution on and analyse them with
# code, which the preview does not have — the page refuses them and fidelity.md says so.
from __future__ import annotations

import io

from aipds.parsers import uploads as up

#: Same cap as an upload in the rest of AI-PDS Web.
MAX_BYTES = up.MAX_UPLOAD_BYTES
#: A converted document is still bounded, like a text file on the page (2MB of text).
MAX_CHARS = 2_000_000


class Refused(ValueError):
    """Refused with a stable code: type, size, damaged, empty."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def docx_text(filename: str, data: bytes) -> dict:
    """A Word document → its text, as the Claude apps extract it. Raises `Refused`."""
    if up._ext(filename) != ".docx":
        raise Refused("type")
    if len(data) > MAX_BYTES:
        raise Refused("size")
    try:
        up._check_zip(".docx", data)
        from docx import Document
        from docx.table import Table
        doc = Document(io.BytesIO(data))
        lines: list[str] = []
        for block in doc.iter_inner_content():
            if isinstance(block, Table):
                for row in block.rows:
                    lines.append("\t".join(cell.text.strip() for cell in row.cells))
                continue
            lines.append(block.text)
    except ValueError as exc:
        raise Refused("damaged") from exc
    except Exception as exc:  # noqa: BLE001 — python-docx / zipfile errors on bad bytes
        raise Refused("damaged") from exc
    text = "\n".join(lines).strip()
    if not text:
        raise Refused("empty")
    return {"name": up._safe_name(filename), "kind": "text", "text": text[:MAX_CHARS],
            "size": len(data)}
