// Attachments on a preview turn, passed to the model the way Claude takes files itself — no
// conversion. The preview validates the target AI tool, so the model must see what it would see
// there: an image as an image block, a PDF as a document block (the model reads its pages), a text
// file as a plain-text document block with its file name as the title. Formats Claude cannot take
// as they are (Word, Excel, PowerPoint, HWPX) are not accepted rather than converted: a converted
// copy is not what a user's real upload would give the model.
//
// The page reads the file in the browser and sends it with the message; nothing is written to
// disk. The conversation log keeps only each attachment's name, kind and size.

export const MAX_FILES = 3;
// Bedrock's per-image limit.
export const MAX_IMAGE_BYTES = 3_750_000;
// A conservative per-PDF budget for one Bedrock request.
export const MAX_PDF_BYTES = 4_500_000;
// Text files are passed whole; this only stops a runaway paste of a huge log.
export const MAX_TEXT_CHARS = 500_000;

const b64Bytes = (n) => Math.ceil((n * 4) / 3) + 4;
const IMAGE_MEDIA = new Set(["image/png", "image/jpeg", "image/gif", "image/webp"]);
const B64 = /^[A-Za-z0-9+/]+=*$/;

const cleanName = (n) => String(n ?? "").replace(/[\r\n]/g, " ").slice(0, 200) || "attachment";
const bad = () => Object.assign(new Error("attachments"), { status: 400 });

/** Validated attachments, or throws { status: 400 }. */
export function check(list) {
  if (list === undefined || list === null) return [];
  if (!Array.isArray(list) || list.length > MAX_FILES) throw bad();
  return list.map((a) => {
    const name = cleanName(a?.name);
    const size = Number(a?.size) || 0;
    if (a?.kind === "image" && IMAGE_MEDIA.has(a.media_type) && typeof a.data === "string"
        && a.data.length <= b64Bytes(MAX_IMAGE_BYTES) && B64.test(a.data)) {
      return { name, kind: "image", media_type: a.media_type, data: a.data, size };
    }
    if (a?.kind === "pdf" && typeof a.data === "string" && a.data.length <= b64Bytes(MAX_PDF_BYTES)
        && B64.test(a.data)) {
      return { name, kind: "pdf", data: a.data, size };
    }
    if (a?.kind === "text" && typeof a.text === "string" && a.text.length <= MAX_TEXT_CHARS) {
      return { name, kind: "text", text: a.text, size };
    }
    throw bad();
  });
}

/** The message as content blocks: the user's text, then each file as Claude takes it. */
export function contentBlocks(message, attachments) {
  const blocks = [{ type: "text", text: message }];
  for (const a of attachments) {
    if (a.kind === "image") {
      blocks.push({ type: "image", source: { type: "base64", media_type: a.media_type, data: a.data } });
    } else if (a.kind === "pdf") {
      blocks.push({ type: "document", title: a.name,
        source: { type: "base64", media_type: "application/pdf", data: a.data } });
    } else {
      blocks.push({ type: "document", title: a.name,
        source: { type: "text", media_type: "text/plain", data: a.text } });
    }
  }
  return blocks;
}

/** What the conversation log keeps: no content. */
export function metadata(attachments) {
  return attachments.map(({ name, kind, size }) => ({ name, kind, size }));
}

/** The text of a message that is only attachments. */
export function placeholder(lang = "ko") {
  return lang === "en" ? "(See the attached file.)" : "(첨부한 파일을 봐 줘.)";
}
