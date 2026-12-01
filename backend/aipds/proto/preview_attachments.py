# backend/aipds/proto/preview_attachments.py — files a validation user attaches in a skill preview.
#
# **Why the backend converts.** Personal AI tools are used with files ("check this contract"), so the
# skill preview (proto-config/templates/skill-runtime) takes attachments — on the same terms as the
# Discovery chat: the same extensions, the same 10MB cap and the same converters
# (aipds/parsers/uploads.py), so the two never drift. The preview runtime is Node and cannot run
# those converters, so its page sends the file here (routes/proto_public, behind the prototype's
# access cookie) and gets back what goes into the next message.
#
# **Nothing is stored.** The result goes back to the page and from there into one turn's message:
# text for documents and data files, an image block for images. The preview has no Read tool
# (runtime/policy.mjs), so a stored file would be unreadable anyway, and keeping uploads out of the
# build tree keeps real data out of source snapshots, exports and the archive. The runtime records
# only each attachment's name, kind and size.
#
# **Differences from the Discovery chat**, both because the preview has no shell or file access:
# a data file (xlsx, csv) comes back as its rows in CSV (capped like any text) rather than a profile
# that points at files to query, and a PDF without a text layer (a scan) is refused — there is no
# original for the model to open.
from __future__ import annotations

import base64

from aipds.parsers import tables
from aipds.parsers import uploads as up

#: Bedrock accepts images up to 3.75MB each; the Discovery cap (10MB) would fail the whole turn.
MAX_IMAGE_BYTES = 3_750_000
#: Same text budget as a Discovery upload's converted copy.
MAX_CHARS = up.MAX_CHARS

ALLOWED = up.ALLOWED
MAX_BYTES = up.MAX_UPLOAD_BYTES


class Refused(ValueError):
    """Refused with a stable code: type, size, image_size, scan, damaged."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _data_text(ext: str, filename: str, data: bytes) -> str:
    if ext == ".xlsx":
        sheets = tables.read_xlsx(data)
    else:
        sheets = [tables.read_csv(data, filename)]
    parts = []
    for sheet in sheets:
        title = f"## {sheet.title}" + (" (hidden)" if getattr(sheet, "hidden", False) else "")
        parts += [title, "", "```csv", tables.to_csv(sheet).rstrip("\n"), "```", ""]
    return "\n".join(parts)


def prepare(filename: str, data: bytes) -> dict:
    """One attachment → what the page sends with the message. Raises `Refused`."""
    ext = up._ext(filename)
    name = up._safe_name(filename)
    if ext not in ALLOWED:
        raise Refused("type")
    if len(data) > MAX_BYTES:
        raise Refused("size")
    if ext in up.IMAGE_EXTS:
        kind = up._image_kind(data)
        if kind is None:
            raise Refused("damaged")
        if len(data) > MAX_IMAGE_BYTES:
            raise Refused("image_size")
        return {"name": name, "kind": "image", "media_type": f"image/{kind}",
                "data": base64.b64encode(data).decode("ascii"), "size": len(data)}
    try:
        if ext in up.DATA_EXTS:
            if ext == ".xlsx":
                up._check_zip(ext, data)
            text, truncated = up._cap(_data_text(ext, name, data))
        else:
            text, truncated = up.convert(filename, data)
    except ValueError as exc:
        raise Refused("damaged") from exc
    except Exception as exc:  # noqa: BLE001 — a parser's own error type for bad bytes
        raise Refused("damaged") from exc
    if not text.strip():
        raise Refused("scan" if ext == ".pdf" else "damaged")
    return {"name": name, "kind": "text", "text": text, "truncated": truncated, "size": len(data)}
