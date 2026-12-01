// Attachments on a preview turn. The page has them converted by AI-PDS Web first (backend
// proto/preview_attachments.py — the Discovery chat's formats and converters) and sends the result
// with the message: text for documents and data files, base64 for images. Here they are checked
// and turned into the message's content blocks. Nothing is written to disk: the conversation log
// keeps only each attachment's name, kind and size.

export const MAX_FILES = 3;
const MAX_TEXT = 60_000;
const MAX_IMAGE_B64 = Math.ceil((3_750_000 * 4) / 3) + 4;
const MEDIA = new Set(["image/png", "image/jpeg", "image/gif", "image/webp"]);

const cleanName = (n) => String(n ?? "").replace(/[\r\n\]]/g, " ").slice(0, 200) || "attachment";

/** Validated attachments, or throws { status: 400 }. */
export function check(list) {
  if (list === undefined || list === null) return [];
  if (!Array.isArray(list) || list.length > MAX_FILES) throw Object.assign(new Error("attachments"), { status: 400 });
  return list.map((a) => {
    const name = cleanName(a?.name);
    if (a?.kind === "text" && typeof a.text === "string" && a.text.length <= MAX_TEXT) {
      return { name, kind: "text", text: a.text, truncated: !!a.truncated, size: Number(a.size) || 0 };
    }
    if (a?.kind === "image" && MEDIA.has(a.media_type) && typeof a.data === "string"
        && a.data.length <= MAX_IMAGE_B64 && /^[A-Za-z0-9+/]+=*$/.test(a.data)) {
      return { name, kind: "image", media_type: a.media_type, data: a.data, size: Number(a.size) || 0 };
    }
    throw Object.assign(new Error("attachments"), { status: 400 });
  });
}

/** The message as content blocks: the user's text, then each attachment. */
export function contentBlocks(message, attachments, lang = "ko") {
  const label = lang === "en" ? "Attached file" : "첨부 파일";
  const cut = lang === "en" ? "(cut at the length limit)" : "(길이 제한으로 뒷부분 생략)";
  const blocks = [{ type: "text", text: message }];
  for (const a of attachments) {
    if (a.kind === "image") {
      blocks.push({ type: "text", text: `[${label}: ${a.name}]` });
      blocks.push({ type: "image", source: { type: "base64", media_type: a.media_type, data: a.data } });
    } else {
      blocks.push({ type: "text", text: `[${label}: ${a.name}${a.truncated ? ` ${cut}` : ""}]\n${a.text}` });
    }
  }
  return blocks;
}

/** What the conversation log keeps: no content. */
export function metadata(attachments) {
  return attachments.map(({ name, kind, size, truncated }) => ({ name, kind, size, ...(truncated ? { truncated } : {}) }));
}

/** The text of a message that is only attachments. */
export function placeholder(lang = "ko") {
  return lang === "en" ? "(See the attached file.)" : "(첨부한 파일을 봐 줘.)";
}
